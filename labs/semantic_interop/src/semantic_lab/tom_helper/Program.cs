using System.Text.Json;
using Microsoft.AnalysisServices.Tabular;
using Microsoft.AnalysisServices.Tabular.Extensions;
using Microsoft.AnalysisServices.Tabular.Serialization;
using Json = System.Text.Json.JsonSerializer;
using TomJson = Microsoft.AnalysisServices.Tabular.JsonSerializer;

// No server connection, model refresh, DAX execution, or hand-written TMDL parser.
// The pinned Microsoft library owns metadata parsing and serialization.
try
{
    if (args.Length < 2) throw new ArgumentException("Expected read|validate|write input [output]");
    Database database = args[0] == "read"
        ? TmdlSerializer.DeserializeDatabaseFromFolder(args[1], MetadataDeserializationOptions.Default.WithErrorOnUnresolvedLinks())
        : TomJson.DeserializeDatabase(File.ReadAllText(args[1]));
    var validation = database.Model.Validate();
    var errors = validation.Errors.Select(error => new {
        message = error.Message, source = error.Source?.ToString()
    }).ToArray();
    if (args[0] == "write")
    {
        if (args.Length != 3) throw new ArgumentException("write requires output folder");
        if (errors.Length > 0) throw new InvalidOperationException("TOM validation failed: " + Json.Serialize(errors));
        TmdlSerializer.SerializeDatabaseToFolder(database, args[2]);
    }
    if (args[0] != "read" && args[0] != "write" && args[0] != "validate")
        throw new ArgumentException("Unknown operation");
    var model = JsonDocument.Parse(TomJson.SerializeDatabase(database)).RootElement;
    Console.WriteLine(Json.Serialize(new {
        ok = true, model, validation = new { deserialized = true, valid = errors.Length == 0, errors },
        serializer = new { name = "Microsoft.AnalysisServices", package_version = "19.118.3",
            assembly_version = typeof(TmdlSerializer).Assembly.GetName().Version?.ToString(),
            runtime = System.Runtime.InteropServices.RuntimeInformation.FrameworkDescription }
    }));
}
catch (Exception exception)
{
    Console.WriteLine(Json.Serialize(new { ok = false, error = exception.Message,
        error_type = exception.GetType().FullName,
        document = exception.GetType().GetProperty("Document")?.GetValue(exception)?.ToString(),
        line = exception.GetType().GetProperty("Line")?.GetValue(exception)?.ToString() }));
    Environment.ExitCode = 1;
}
