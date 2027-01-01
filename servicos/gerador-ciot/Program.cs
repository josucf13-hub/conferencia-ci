// Serviço interno mínimo do CIOT da frota própria (#89): carrega a DLL oficial da ANTT e devolve o número
// que ela gera. Não copia a lógica da DLL nem fala com a ANTT por conta própria; declarar, encerrar e
// cancelar ficam no app Python (rota/emissor/ciot.py), com o A1 da Empresa.
//
// CIOT_DLL: caminho do GeradorCIOTShared.dll (fora do repositório). Escuta só em 127.0.0.1 por padrão
// (ASPNETCORE_URLS troca, por exemplo para a rede interna do compose, sem publicar porta).
using System.Reflection;
using System.Text.RegularExpressions;

var caminho = Environment.GetEnvironmentVariable("CIOT_DLL");
if (string.IsNullOrEmpty(caminho) || !File.Exists(caminho))
{
    Console.Error.WriteLine("Defina CIOT_DLL com o caminho do GeradorCIOTShared.dll da ANTT.");
    return 2;
}
var tipo = Assembly.LoadFrom(caminho).GetType("GeradorCIOTShared.GeradorCIOTService_v3", throwOnError: true)!;
var gerar = tipo.GetMethod("GerarCIOT", [typeof(string)])
    ?? throw new MissingMethodException(tipo.FullName, "GerarCIOT(string)");
object? gerador = null;  // criado na primeira geração: só ela abre conexão
var trava = new Lock();

var builder = WebApplication.CreateBuilder(args);
if (string.IsNullOrEmpty(builder.Configuration["urls"]))
    builder.WebHost.UseUrls("http://127.0.0.1:8790");
var app = builder.Build();

app.MapGet("/saude", () => Results.Json(new { dll = Path.GetFileName(caminho), metodo = gerar.ToString() }));

app.MapPost("/gerar", (Pedido pedido) =>
{
    var documento = Regex.Replace(pedido.Documento ?? "", @"\D", "");
    if (documento.Length is not (11 or 14))
        return Results.Json(new { erro = "Informe o CPF ou CNPJ de quem gera o CIOT." }, statusCode: 400);
    string? numero;
    try
    {
        lock (trava)
        {
            gerador ??= Activator.CreateInstance(tipo);
            numero = gerar.Invoke(gerador, [documento]) as string;
        }
    }
    catch (TargetInvocationException erro)
    {
        return Results.Json(new { erro = erro.InnerException?.Message ?? erro.Message }, statusCode: 502);
    }
    numero = Regex.Replace(numero ?? "", @"\D", "");
    return numero.Length == 12
        ? Results.Json(new { ciot = numero })
        : Results.Json(new { erro = "A biblioteca da ANTT não devolveu um CIOT de 12 números." }, statusCode: 502);
});

app.Run();
return 0;

record Pedido(string? Documento);
