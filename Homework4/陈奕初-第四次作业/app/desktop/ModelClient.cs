using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Net;
using System.Net.Http;
using System.Net.Http.Headers;
using System.Net.Sockets;
using System.Text;
using System.Threading;
using System.Web.Script.Serialization;

internal sealed class ModelClient : IDisposable
{
    private static readonly Encoding Utf8 = new UTF8Encoding(false);
    private static readonly string WindowsCurl = Path.Combine(Environment.SystemDirectory, "curl.exe");
    private readonly HttpClient client = new HttpClient(new HttpClientHandler {
        AllowAutoRedirect = false, UseCookies = false,
        AutomaticDecompression = DecompressionMethods.GZip | DecompressionMethods.Deflate
    }) { Timeout = TimeSpan.FromSeconds(65), MaxResponseContentBufferSize = 1024 * 1024 };

    internal object Status()
    {
        try {
            var config = ReadModelConfig();
            return new { model = config == null ? "" : config.Model, planningMode = config == null ? "" : config.PlanningMode };
        }
        catch (Exception) { return new { error = "模型配置格式无效，请检查 model.config.json。" }; }
    }

    internal object Complete(object messages)
    {
        var serializer = new JavaScriptSerializer { MaxJsonLength = 64000, RecursionLimit = 20 };
        if (!(messages is System.Collections.IList)) throw new InvalidOperationException("模型消息格式无效。");
        ModelConfig config;
        try { config = ReadModelConfig(); }
        catch (Exception) { throw new InvalidOperationException("请检查 model.config.json 中的 JSON、接口地址和模型名。"); }
        if (config == null) throw new InvalidOperationException("请先填写本地 model.config.json。");
        try
        {
            var payload = new { model = config.Model, messages = messages, stream = false };
            string body = serializer.Serialize(payload);
            var elapsed = Stopwatch.StartNew();
            using (var cancellation = new CancellationTokenSource(TimeSpan.FromSeconds(65)))
            for (int i = 0; i < config.Endpoints.Length; i++)
            {
                Uri endpoint = config.Endpoints[i];
                UpstreamReply upstream = endpoint.Scheme == "https" && File.Exists(WindowsCurl)
                    ? SendWithCurl(endpoint, config.ApiKey, body, 65 - (int)elapsed.Elapsed.TotalSeconds)
                    : SendWithHttpClient(endpoint, config.ApiKey, body, cancellation.Token);
                int status = upstream.Status;
                bool ok = status >= 200 && status < 300;
                string raw = Utf8.GetString(upstream.Body).TrimStart();
                var reply = ReadModelReply(raw);
                object errors;
                bool hasProviderError = reply != null && reply.TryGetValue("error", out errors);
                bool html = upstream.MediaType.IndexOf("text/html", StringComparison.OrdinalIgnoreCase) >= 0 || raw.StartsWith("<", StringComparison.Ordinal);
                bool wrongPath = ((status == 404 || status == 405) && !hasProviderError) || (ok && html);
                if (wrongPath && i + 1 < config.Endpoints.Length) continue;
                if (!ok)
                {
                    throw new InvalidOperationException(ProviderError(status, raw));
                }
                object choices;
                if (reply == null || !reply.TryGetValue("choices", out choices) || !(choices is System.Collections.IList))
                {
                    throw new InvalidOperationException(hasProviderError ? ProviderError(status, raw)
                        : "模型地址返回了网页或非 Chat Completions 响应。请检查 endpoint 路径。");
                }
                return reply;
            }
            throw new InvalidOperationException("没有可用的模型接口地址。");
        }
        catch (OperationCanceledException) { throw new InvalidOperationException("连接模型超时。请检查网络或系统代理。"); }
        catch (HttpRequestException error) { throw new InvalidOperationException(NetworkError(error)); }
        catch (FormatException) { throw new InvalidOperationException("密钥格式不正确。"); }
    }

    private sealed class UpstreamReply
    {
        internal int Status;
        internal string MediaType;
        internal byte[] Body;
    }

    private sealed class TransportException : Exception
    {
        internal TransportException(string message) : base(message) { }
    }

    private UpstreamReply SendWithHttpClient(Uri endpoint, string apiKey, string body, CancellationToken token)
    {
        using (var request = new HttpRequestMessage(HttpMethod.Post, endpoint))
        {
            if (!String.IsNullOrEmpty(apiKey)) request.Headers.Authorization = new AuthenticationHeaderValue("Bearer", apiKey);
            request.Content = new StringContent(body, Utf8, "application/json");
            using (HttpResponseMessage response = client.SendAsync(request, token).GetAwaiter().GetResult())
                return new UpstreamReply { Status = (int)response.StatusCode,
                    MediaType = response.Content.Headers.ContentType == null ? "" : response.Content.Headers.ContentType.MediaType,
                    Body = response.Content.ReadAsByteArrayAsync().GetAwaiter().GetResult() };
        }
    }

    private static string CurlValue(string value)
    {
        return "\"" + value.Replace("\\", "\\\\").Replace("\"", "\\\"")
            .Replace("\r", "\\r").Replace("\n", "\\n").Replace("\t", "\\t") + "\"";
    }

    private static UpstreamReply SendWithCurl(Uri endpoint, string apiKey, string body, int remaining)
    {
        if (remaining <= 0) throw new OperationCanceledException();
        var settings = new StringBuilder("silent\nshow-error\nconnect-timeout = 12\nmax-filesize = 1048576\n");
        settings.Append("max-time = ").Append(remaining).Append('\n');
        settings.Append("url = ").Append(CurlValue(endpoint.AbsoluteUri)).Append('\n');
        settings.Append("header = \"Content-Type: application/json\"\n");
        settings.Append("write-out = ").Append(CurlValue("\n%{http_code}\t%{content_type}")).Append('\n');
        if (endpoint.IsLoopback) settings.Append("noproxy = \"*\"\n");
        else if (String.IsNullOrWhiteSpace(Environment.GetEnvironmentVariable("HTTPS_PROXY"))
            && String.IsNullOrWhiteSpace(Environment.GetEnvironmentVariable("ALL_PROXY")))
        {
            var proxy = WebRequest.GetSystemWebProxy();
            if (!proxy.IsBypassed(endpoint))
                settings.Append("proxy = ").Append(CurlValue(proxy.GetProxy(endpoint).AbsoluteUri)).Append('\n');
        }
        if (!String.IsNullOrEmpty(apiKey))
        {
            if (apiKey.IndexOfAny(new[] { '\r', '\n' }) >= 0) throw new FormatException();
            settings.Append("header = ").Append(CurlValue("Authorization: Bearer " + apiKey)).Append('\n');
        }
        settings.Append("data-binary = ").Append(CurlValue(body)).Append('\n');
        var start = new ProcessStartInfo(WindowsCurl, "-q --config -") {
            UseShellExecute = false, CreateNoWindow = true, RedirectStandardInput = true,
            RedirectStandardOutput = true, RedirectStandardError = true, StandardOutputEncoding = Utf8
        };
        using (var process = new Process { StartInfo = start })
        {
            try { process.Start(); }
            catch (System.ComponentModel.Win32Exception)
            { throw new TransportException("无法启动 Windows 的 HTTPS 客户端。可改用离线规划。"); }
            var output = process.StandardOutput.ReadToEndAsync();
            var stderr = process.StandardError.ReadToEndAsync();
            try
            {
                // Send the credential via the pipe, keeping it off the command line and disk.
                byte[] config = Utf8.GetBytes(settings.ToString());
                process.StandardInput.BaseStream.Write(config, 0, config.Length);
                process.StandardInput.Close();
            }
            catch (IOException) { }
            if (!process.WaitForExit((remaining + 2) * 1000))
            {
                process.Kill();
                throw new OperationCanceledException();
            }
            if (process.ExitCode != 0) throw new TransportException(CurlError(process.ExitCode));
            string raw = output.GetAwaiter().GetResult();
            stderr.GetAwaiter().GetResult();
            int end = raw.LastIndexOf('\n');
            int status;
            if (end < 0) throw new TransportException("模型服务返回了不完整的 HTTP 响应。");
            string[] footer = raw.Substring(end + 1).Split(new[] { '\t' }, 2);
            if (!int.TryParse(footer[0], out status)) throw new TransportException("模型服务返回了不完整的 HTTP 响应。");
            return new UpstreamReply { Status = status, MediaType = footer.Length > 1 ? footer[1] : "",
                Body = Utf8.GetBytes(raw.Substring(0, end)) };
        }
    }

    private static string CurlError(int code)
    {
        switch (code)
        {
            case 5: return "无法解析代理地址。请检查系统代理。";
            case 6: return "无法解析模型服务的域名。请检查 endpoint 和 DNS。";
            case 7: return "无法连接模型服务的端口。请检查服务器端口和系统代理。";
            case 28: return "连接模型超时。请检查网络或系统代理。";
            case 35:
            case 51:
            case 60: return "模型服务的 HTTPS 握手或证书验证失败。";
            default: return "模型网络请求失败（连接代码 " + code + "）。可检查网络，或改用离线规划。";
        }
    }

    private static Dictionary<string, object> ReadModelReply(string raw)
    {
        if (!raw.StartsWith("{", StringComparison.Ordinal)) return null;
        try { return new JavaScriptSerializer().Deserialize<Dictionary<string, object>>(raw); }
        catch (ArgumentException) { return null; }
        catch (InvalidOperationException) { return null; }
    }

    private static string ProviderError(int status, string raw)
    {
        string diagnostic = raw.ToLowerInvariant();
        if (diagnostic.Contains("model_not_found") || diagnostic.Contains("model not found")
            || diagnostic.Contains("invalid_model") || diagnostic.Contains("unknown model"))
            return "服务商找不到该模型。请将 model 改为服务商提供的模型 ID。";
        if (status == 401) return "模型 API 拒绝认证（HTTP 401）。请检查配置的 API 密钥。";
        if (status == 403) return "模型 API 拒绝访问（HTTP 403）。请检查密钥的模型权限。";
        if (status == 429) return "模型 API 请求超限（HTTP 429）。请检查额度或稍后重试。";
        if (status == 404 || status == 405)
            return "未找到兼容的 Chat Completions 路径（HTTP " + status + "）。请检查 endpoint。";
        if (status == 301 || status == 302 || status == 303 || status == 307 || status == 308)
            return "模型 API 返回重定向。请在 endpoint 填写最终的 API 地址。";
        return "模型 API 返回 HTTP " + status + "。请检查所选模型是否支持 Chat Completions。";
    }

    private static string NetworkError(Exception error)
    {
        for (Exception cause = error; cause != null; cause = cause.InnerException)
        {
            var web = cause as WebException;
            if (web != null)
            {
                switch (web.Status)
                {
                    case WebExceptionStatus.NameResolutionFailure:
                        return "无法解析模型服务的域名。请检查 endpoint 和 DNS。";
                    case WebExceptionStatus.ProxyNameResolutionFailure:
                        return "无法解析系统代理地址。请检查 Windows 代理。";
                    case WebExceptionStatus.TrustFailure:
                    case WebExceptionStatus.SecureChannelFailure:
                        return "模型服务的 HTTPS 握手或证书验证失败。";
                    case WebExceptionStatus.ConnectFailure:
                        return "无法连接模型服务的端口。请检查服务器端口和 Windows 代理。";
                    case WebExceptionStatus.Timeout:
                        return "连接模型超时。请检查网络或系统代理。";
                }
            }
            var socket = cause as SocketException;
            if (socket != null)
            {
                if (socket.SocketErrorCode == SocketError.HostNotFound || socket.SocketErrorCode == SocketError.TryAgain)
                    return "无法解析模型服务的域名。请检查 endpoint 和 DNS。";
                return "模型网络连接失败。请检查服务器端口或系统代理。";
            }
        }
        return "无法建立到模型服务的连接。请在「模型接入」测试，或改用离线规划。";
    }

    private sealed class ModelConfig
    {
        internal Uri[] Endpoints;
        internal string Model;
        internal string ApiKey;
        internal string PlanningMode;
    }

    private static string ConfigValue(Dictionary<string, object> config, string name)
    {
        object value;
        return ((config.TryGetValue(name, out value) ? value as string : null) ?? "").Trim();
    }

    private static ModelConfig ReadModelConfig()
    {
        string directory = AppDomain.CurrentDomain.BaseDirectory;
        string path = Environment.GetEnvironmentVariable("PLANNER_MODEL_CONFIG");
        if (String.IsNullOrWhiteSpace(path)) {
            path = Path.Combine(directory, "model.config.json");
            if (!File.Exists(path) && String.Equals(new DirectoryInfo(directory).Name, "outputs", StringComparison.OrdinalIgnoreCase))
                path = Path.GetFullPath(Path.Combine(directory, "..", "app", "model.config.json"));
        }
        if (!File.Exists(path)) return null;
        var config = new JavaScriptSerializer().Deserialize<Dictionary<string, object>>(File.ReadAllText(path, Utf8));
        if (config == null) throw new FormatException();
        string endpoint = ConfigValue(config, "endpoint");
        string model = ConfigValue(config, "model");
        if (endpoint.Length == 0 && model.Length == 0) return null;
        Uri uri;
        if (model.Length == 0 || !Uri.TryCreate(endpoint, UriKind.Absolute, out uri)
            || uri.UserInfo.Length > 0 || uri.Fragment.Length > 0 || uri.Query.Length > 0
            || !(uri.Scheme == "https" || (uri.Scheme == "http" && uri.IsLoopback))) throw new FormatException();
        string basePath = uri.AbsolutePath.TrimEnd('/');
        const string suffix = "/chat/completions";
        string[] paths;
        if (basePath.Length == 0)
            paths = uri.IsLoopback && uri.Scheme == "http" ? new[] { suffix, "/v1" + suffix } : new[] { "/v1" + suffix, suffix };
        else if (basePath == suffix) paths = new[] { suffix, "/v1" + suffix };
        else paths = new[] { basePath.EndsWith(suffix, StringComparison.Ordinal) ? basePath : basePath + suffix };
        var endpoints = new Uri[paths.Length];
        for (int i = 0; i < paths.Length; i++) endpoints[i] = new UriBuilder(uri) { Path = paths[i] }.Uri;
        string planningMode = ConfigValue(config, "planningMode");
        return new ModelConfig { Endpoints = endpoints, Model = model, ApiKey = ConfigValue(config, "apiKey"),
            PlanningMode = (planningMode == "online" || planningMode == "offline") ? planningMode : "" };
    }

    public void Dispose() { client.Dispose(); }
}
