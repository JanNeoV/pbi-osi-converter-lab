param(
    [Parameter(Mandatory=$true)][string]$Project,
    [Parameter(Mandatory=$true)][string]$Output
)
$ErrorActionPreference = 'Stop'
$projectPath = (Resolve-Path -LiteralPath $Project).Path
if (Test-Path -LiteralPath $Output) { throw 'Output already exists; choose a new JSON file.' }
$pbiPackage = Get-AppxPackage Microsoft.MicrosoftPowerBIDesktop
if (-not $pbiPackage) { throw 'This runner requires the Windows Store Power BI Desktop installation.' }
$bin = Join-Path $pbiPackage.InstallLocation 'bin'
$client = Join-Path $bin 'Microsoft.PowerBI.AdomdClient.dll'
[void][Reflection.Assembly]::LoadFrom($client)
$desktop = @(Get-CimInstance Win32_Process -Filter "name='PBIDesktop.exe'" | Where-Object { $_.CommandLine -and $_.CommandLine.Contains($projectPath) })
if ($desktop.Count -ne 1) { throw "Open exactly one Desktop process with the specified project path; found $($desktop.Count)." }
$engine = @(Get-CimInstance Win32_Process -Filter "name='msmdsrv.exe'" | Where-Object ParentProcessId -eq $desktop[0].ProcessId)
if ($engine.Count -ne 1) { throw 'Expected one local Analysis Services process for this Desktop project.' }
if (-not ($engine[0].CommandLine -match '-s "([^"]+)"')) { throw 'Cannot resolve local engine workspace.' }
$dataPath = $Matches[1]
$port = [IO.File]::ReadAllText((Join-Path $dataPath 'msmdsrv.port.txt'), [Text.Encoding]::Unicode).Trim()
$connection = New-Object Microsoft.AnalysisServices.AdomdClient.AdomdConnection("Data Source=localhost:$port")
$queryPath = Join-Path $PSScriptRoot '../fixtures/native_roundtrip/validate.dax'
$pack = [IO.File]::ReadAllText((Resolve-Path -LiteralPath $queryPath).Path)
$queries = [ordered]@{
    counts = 'EVALUATE ROW("Sessions", COUNTROWS(Sessions), "Orders", COUNTROWS(Orders))'
    measures = 'SELECT [Name], [Expression], [FormatString] FROM $SYSTEM.TMSCHEMA_MEASURES'
}
$queryNumber = 0
foreach ($query in [regex]::Split($pack, '(?m)(?=^EVALUATE)')) {
    if ($query.StartsWith('EVALUATE')) { $queryNumber++; $queries["business_$queryNumber"] = $query }
}
$result = [ordered]@{
    schema_version = 1; execution_origin = 'LOCAL_POWER_BI_DESKTOP_ADOMD'; utc = [DateTime]::UtcNow.ToString('o')
    desktopVersion = $pbiPackage.Version.ToString()
    clientFileVersion = (Get-Item -LiteralPath $client).VersionInfo.FileVersion
    engineFileVersion = (Get-Item -LiteralPath (Join-Path $bin 'msmdsrv.exe')).VersionInfo.FileVersion
    query_pack_sha256 = (Get-FileHash -LiteralPath $queryPath -Algorithm SHA256).Hash.ToLower()
    queries = @()
}
try {
    $connection.Open()
    $result.serverVersion = $connection.ServerVersion
    foreach ($name in $queries.Keys) {
        $entry = [ordered]@{name=$name; query=$queries[$name]; status='NOT_EXECUTED'}
        try {
            $command = $connection.CreateCommand()
            $command.CommandText = $queries[$name]
            $reader = $command.ExecuteReader()
            $columns = @()
            for ($i=0; $i -lt $reader.FieldCount; $i++) { $columns += $reader.GetName($i) }
            $rows = @()
            while ($reader.Read()) {
                $row = [ordered]@{}
                for ($i=0; $i -lt $reader.FieldCount; $i++) {
                    $value = $reader.GetValue($i)
                    $row[$columns[$i]] = $(if ($value -is [DBNull]) { $null } else { $value })
                }
                $rows += $row
            }
            $reader.Close()
            $entry.status='EXECUTED'; $entry.columns=$columns; $entry.rows=$rows
        } catch { $entry.status='FAILED'; $entry.error=$_.Exception.Message }
        $result.queries += $entry
    }
} catch { $result.connectionError=$_.Exception.Message }
finally { $connection.Close() }
$result | ConvertTo-Json -Depth 30 | Set-Content -LiteralPath $Output -Encoding UTF8
Write-Output "Retained local DAX evidence: $Output"
if ($result.connectionError -or @($result.queries | Where-Object status -ne 'EXECUTED').Count) { exit 1 }
