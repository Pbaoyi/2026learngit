using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.Globalization;
using System.IO;
using System.IO.Compression;
using System.Net;
using System.Net.Http;
using System.Net.Http.Headers;
using System.Net.Sockets;
using System.Reflection;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Web.Script.Serialization;
using System.Windows.Forms;

internal static class Launcher
{
    [STAThread]
    private static void Main(string[] args)
    {
        Application.EnableVisualStyles();
        Application.SetCompatibleTextRenderingDefault(false);
        try
        {
            ServicePointManager.SecurityProtocol = SecurityProtocolType.SystemDefault;
            int port = 0;
            int portArg = Array.IndexOf(args, "--port");
            if (portArg >= 0) port = int.Parse(args[portArg + 1], CultureInfo.InvariantCulture);
            using (var host = new PlannerHost(port))
            using (var window = new PlannerWindow(host.Address))
            {
                if (Array.IndexOf(args, "--no-browser") < 0)
                    window.Shown += (sender, eventArgs) => window.OpenPlanner();
                Application.Run(window);
            }
        }
        catch (Exception failure)
        {
            MessageBox.Show("无法启动上海公共交通出行规划。\n\n" + failure.Message,
                "启动失败", MessageBoxButtons.OK, MessageBoxIcon.Error);
        }
    }
}

internal sealed class PlannerWindow : Form
{
    private readonly string address;

    internal PlannerWindow(string address)
    {
        this.address = address;
        Text = "上海公共交通出行规划";
        Font = new Font("Microsoft YaHei UI", 10);
        BackColor = Color.White;
        StartPosition = FormStartPosition.CenterScreen;
        FormBorderStyle = FormBorderStyle.FixedDialog;
        MaximizeBox = false;
        ClientSize = new Size(455, 240);
        AutoScaleMode = AutoScaleMode.Font;

        var title = new Label {
            Text = "上海公共交通出行规划", Font = new Font(Font.FontFamily, 18, FontStyle.Bold),
            ForeColor = Color.FromArgb(19, 76, 58), AutoSize = true, Location = new Point(24, 22)
        };
        var description = new Label {
            Text = "规划界面在默认浏览器中打开。保留这个窗口即可继续使用，退出会结束本次会话。",
            Location = new Point(27, 73), Size = new Size(397, 50)
        };
        var url = new TextBox {
            Text = address, ReadOnly = true, Location = new Point(27, 125), Width = 397
        };
        var open = new Button { Text = "打开规划界面", Location = new Point(27, 174), Size = new Size(151, 36) };
        var close = new Button { Text = "退出", Location = new Point(319, 174), Size = new Size(105, 36) };
        open.Click += (sender, args) => OpenPlanner();
        close.Click += (sender, args) => Close();
        AcceptButton = open;
        Controls.AddRange(new Control[] { title, description, url, open, close });
    }

    internal void OpenPlanner()
    {
        try
        {
            Process.Start(new ProcessStartInfo(address) { UseShellExecute = true });
        }
        catch
        {
            MessageBox.Show("无法打开默认浏览器。可将窗口中的本机地址复制到 Edge 或 Chrome。",
                Text, MessageBoxButtons.OK, MessageBoxIcon.Information);
        }
    }
}

internal sealed class PlannerHost : IDisposable
{
    private static readonly Encoding Utf8 = new UTF8Encoding(false);
    private static readonly string WindowsCurl = Path.Combine(Environment.SystemDirectory, "curl.exe");
    private const string Json = "application/json; charset=utf-8";
    private const int BodyLimit = 64000;
    private readonly TcpListener listener;
    private readonly Dictionary<string, Asset> assets;
    private readonly HttpClient client;
    private readonly string authority;
    private readonly string origin;
    internal readonly string Address;

    internal PlannerHost(int port)
    {
        assets = LoadAssets();
        client = new HttpClient(new HttpClientHandler {
            AllowAutoRedirect = false, UseCookies = false,
            AutomaticDecompression = DecompressionMethods.GZip | DecompressionMethods.Deflate
        }) {
            Timeout = TimeSpan.FromSeconds(65), MaxResponseContentBufferSize = 1024 * 1024
        };
        listener = StartListener(port);
        authority = "127.0.0.1:" + ((IPEndPoint)listener.LocalEndpoint).Port;
        origin = "http://" + authority;
        Address = origin + "/";
        new Thread(AcceptClients) { IsBackground = true }.Start();
    }

    private static TcpListener StartListener(int port)
    {
        var listener = new TcpListener(IPAddress.Loopback, port) { ExclusiveAddressUse = true };
        try
        {
            listener.Start();
            return listener;
        }
        catch (SocketException failure)
        {
            listener.Stop();
            if (port != 0 && (failure.SocketErrorCode == SocketError.AddressAlreadyInUse ||
                              failure.SocketErrorCode == SocketError.AccessDenied))
                return StartListener(0);
            throw;
        }
    }

    private sealed class Asset
    {
        internal string Type;
        internal byte[] Data;
        internal byte[] Gzip;
    }

    private static Dictionary<string, Asset> LoadAssets()
    {
        var mime = new Dictionary<string, string> {
            { ".html", "text/html; charset=utf-8" }, { ".css", "text/css; charset=utf-8" },
            { ".js", "text/javascript; charset=utf-8" }, { ".json", Json },
            { ".geojson", "application/geo+json; charset=utf-8" }, { ".gz", "application/gzip" }
        };
        var result = new Dictionary<string, Asset>(StringComparer.Ordinal);
        using (Stream archive = Assembly.GetExecutingAssembly().GetManifestResourceStream("planner.assets"))
        using (var zip = new ZipArchive(archive, ZipArchiveMode.Read))
        {
            foreach (ZipArchiveEntry entry in zip.Entries)
            {
                string path = entry.FullName == "index.html" ? "/" : "/" + entry.FullName;
                using (var file = entry.Open())
                using (var data = new MemoryStream())
                {
                    file.CopyTo(data);
                    var asset = new Asset { Type = mime[Path.GetExtension(entry.Name)], Data = data.ToArray() };
                    if (asset.Data.Length > 10000 && Path.GetExtension(entry.Name) != ".gz")
                    {
                        using (var compressed = new MemoryStream())
                        {
                            using (var stream = new GZipStream(compressed, CompressionLevel.Fastest, true))
                                stream.Write(asset.Data, 0, asset.Data.Length);
                            asset.Gzip = compressed.ToArray();
                        }
                    }
                    result.Add(path, asset);
                }
            }
        }
        return result;
    }

    private void AcceptClients()
    {
        while (true)
        {
            TcpClient connection;
            try { connection = listener.AcceptTcpClient(); }
            catch (SocketException) { return; }
            catch (ObjectDisposedException) { return; }
            ThreadPool.QueueUserWorkItem(HandleClient, connection);
        }
    }

    private static string ReadLine(Stream stream, int limit)
    {
        var line = new StringBuilder();
        int c;
        while ((c = stream.ReadByte()) >= 0 && c != 10)
        {
            if (line.Length >= limit) throw new IOException("HTTP header too long");
            line.Append((char)c);
        }
        return c < 0 && line.Length == 0 ? null : line.ToString().TrimEnd('\r');
    }

    private static string Header(Dictionary<string, string> headers, string name)
    {
        string value;
        return headers.TryGetValue(name, out value) ? value : "";
    }

    private void HandleClient(object item)
    {
        using (var connection = (TcpClient)item)
        {
            connection.ReceiveTimeout = 5000;
            connection.SendTimeout = 5000;
            using (var stream = new BufferedStream(connection.GetStream(), 8192))
            {
                try
                {
                    string line = ReadLine(stream, 4096);
                    if (line == null) return;
                    string[] request = line.Split(' ');
                    var headers = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
                    for (int i = 0; i < 60; i++)
                    {
                        line = ReadLine(stream, 8192);
                        if (String.IsNullOrEmpty(line)) break;
                        int colon = line.IndexOf(':');
                        if (colon < 1) throw new IOException("Invalid HTTP header");
                        headers.Add(line.Substring(0, colon), line.Substring(colon + 1).Trim());
                    }
                    if (request.Length != 3 || !request[1].StartsWith("/", StringComparison.Ordinal)
                        || Header(headers, "Host") != authority || !String.IsNullOrEmpty(Header(headers, "Transfer-Encoding")))
                    {
                        Error(stream, 400, "本机请求无效。");
                        return;
                    }
                    string method = request[0];
                    string path = request[1].Split('?')[0];
                    if (method == "GET" && path == "/api/model")
                    {
                        ModelStatus(stream);
                        return;
                    }
                    if (method == "POST" && (path == "/api/chat" || path == "/api/transit-info" || path == "/api/amap-directions"))
                    {
                        if (Header(headers, "Origin") != origin || Header(headers, "X-Planner-Request") != "1"
                            || !Header(headers, "Content-Type").StartsWith("application/json", StringComparison.OrdinalIgnoreCase))
                        {
                            Error(stream, 403, "仅允许从规划界面调用。");
                            return;
                        }
                        int length;
                        if (!int.TryParse(Header(headers, "Content-Length"), out length) || length <= 0 || length > BodyLimit)
                        {
                            Error(stream, 413, "请求内容过长或为空。");
                            return;
                        }
                        var body = new byte[length];
                        for (int offset = 0; offset < length;)
                        {
                            int read = stream.Read(body, offset, length - offset);
                            if (read == 0) throw new IOException("Truncated HTTP body");
                            offset += read;
                        }
                        if (path == "/api/chat") HandleChat(stream, Utf8.GetString(body));
                        else if (path == "/api/amap-directions") HandleAmapDirections(stream, Utf8.GetString(body));
                        else HandleTransitInfo(stream, Utf8.GetString(body));
                        return;
                    }
                    if (method != "GET" && method != "HEAD") { Error(stream, 405, "请求方法无效。"); return; }
                    if (path == "/favicon.ico") { Write(stream, 204, "", new byte[0], true, false); return; }
                    Asset asset;
                    if (!assets.TryGetValue(path, out asset)) { Error(stream, 404, "页面不存在。"); return; }
                    bool gzip = asset.Gzip != null && Header(headers, "Accept-Encoding").Contains("gzip");
                    Write(stream, 200, asset.Type, gzip ? asset.Gzip : asset.Data, method == "HEAD", gzip);
                }
                catch (IOException) { }
                catch (SocketException) { }
                catch (ObjectDisposedException) { }
                catch (ArgumentException) { Error(stream, 400, "本机请求格式无效。"); }
            }
        }
    }

    private static List<Dictionary<string, object>> ObjectRows(Dictionary<string, object> data, string field, int count)
    {
        var result = new List<Dictionary<string, object>>();
        object raw;
        if (data == null || !data.TryGetValue(field, out raw)) return result;
        var rows = raw as System.Collections.IList;
        if (rows == null) return result;
        foreach (object row in rows)
        {
            var item = row as Dictionary<string, object>;
            if (item != null) result.Add(item);
            if (result.Count == count) break;
        }
        return result;
    }

    private static List<Dictionary<string, object>> PendingTransitRows(List<Dictionary<string, object>> rows,
        Dictionary<string, object> collected, HashSet<string> keys)
    {
        var pending = new List<Dictionary<string, object>>();
        foreach (var row in rows)
        {
            string key = ConfigValue(row, "key");
            DateTimeOffset at;
            if (key.Length > 0 && key.Length <= 80 && !collected.ContainsKey(key) && keys.Add(key)
                && DateTimeOffset.TryParse(ConfigValue(row, "at"), CultureInfo.InvariantCulture, DateTimeStyles.None, out at)) pending.Add(row);
        }
        return pending;
    }

    private void HandleTransitInfo(Stream stream, string json)
    {
        var serializer = new JavaScriptSerializer { MaxJsonLength = 1024 * 1024, RecursionLimit = 20 };
        var arrivals = new Dictionary<string, object>();
        var bikes = new Dictionary<string, object>();
        try
        {
            var input = serializer.Deserialize<Dictionary<string, object>>(json);
            var busRows = ObjectRows(input, "bus", 16);
            var bikeRows = ObjectRows(input, "bike", 16);
            string path = ServiceConfigPath("transit.config.json", "PLANNER_TRANSIT_CONFIG");
            var providers = File.Exists(path) ? ObjectRows(serializer.Deserialize<Dictionary<string, object>>(File.ReadAllText(path, Utf8)), "providers", 8)
                : new List<Dictionary<string, object>>();
            var now = DateTimeOffset.UtcNow;
            foreach (string name in new[] { "suishenxing", "amap" })
            {
                var config = providers.Find(row => ConfigValue(row, "name") == name && ConfigValue(row, "endpoint").Length > 0);
                Uri url;
                if (config == null || !Uri.TryCreate(ConfigValue(config, "endpoint"), UriKind.Absolute, out url)
                    || url.UserInfo.Length != 0 || url.Fragment.Length != 0
                    || !(url.Scheme == "https" || (url.Scheme == "http" && url.IsLoopback))) continue;
                var busKeys = new HashSet<string>();
                var bikeKeys = new HashSet<string>();
                var pendingBus = PendingTransitRows(busRows, arrivals, busKeys);
                var pendingBike = PendingTransitRows(bikeRows, bikes, bikeKeys);
                if (pendingBus.Count == 0 && pendingBike.Count == 0) break;
                try
                {
                    string body = serializer.Serialize(new { bus = pendingBus, bike = pendingBike });
                    UpstreamReply response;
                    using (var cancellation = new CancellationTokenSource(TimeSpan.FromMilliseconds(1650)))
                        response = SendWithHttpClient(url, ConfigValue(config, "apiKey"), body, cancellation.Token);
                    if (response.Status < 200 || response.Status >= 300) continue;
                    var payload = serializer.Deserialize<Dictionary<string, object>>(Utf8.GetString(response.Body));
                    foreach (var item in ObjectRows(payload, "arrivals", 32))
                    {
                        string key = ConfigValue(item, "key");
                        object raw;
                        if (!busKeys.Contains(key) || arrivals.ContainsKey(key) || !item.TryGetValue("departures", out raw)) continue;
                        var rows = raw as System.Collections.IList;
                        if (rows == null) continue;
                        var departures = new List<string>();
                        foreach (object value in rows)
                        {
                            string time = value as string;
                            DateTimeOffset parsed;
                            if (time != null && DateTimeOffset.TryParse(time, CultureInfo.InvariantCulture, DateTimeStyles.None, out parsed)
                                && parsed >= now.AddMinutes(-2) && parsed <= now.AddMinutes(45)) departures.Add(time);
                            if (departures.Count == 12) break;
                        }
                        if (departures.Count > 0) arrivals[key] = new { key, provider = name, departures };
                    }
                    foreach (var item in ObjectRows(payload, "bikes", 32))
                    {
                        string key = ConfigValue(item, "key");
                        object value;
                        if (bikeKeys.Contains(key) && !bikes.ContainsKey(key) && item.TryGetValue("available", out value) && value is bool)
                            bikes[key] = new { key, provider = name, available = (bool)value };
                    }
                }
                catch (Exception) { /* Another provider or the local timetable can answer. */ }
            }
        }
        catch (Exception) { /* Malformed or absent configuration uses offline planning. */ }
        var result = new { arrivals = new List<object>(arrivals.Values), bikes = new List<object>(bikes.Values) };
        Write(stream, 200, Json, Utf8.GetBytes(serializer.Serialize(result)), false, false);
    }

    private static bool AmapPoint(string value)
    {
        if (!Regex.IsMatch(value, @"\A[0-9]{3}\.[0-9]{6},[0-9]{2}\.[0-9]{6}\z")) return false;
        string[] point = value.Split(',');
        double lon = Double.Parse(point[0], CultureInfo.InvariantCulture);
        double lat = Double.Parse(point[1], CultureInfo.InvariantCulture);
        return lon >= 120.8 && lon <= 122.26 && lat >= 30.59 && lat <= 32.01;
    }

    private void HandleAmapDirections(Stream stream, string json)
    {
        var serializer = new JavaScriptSerializer { MaxJsonLength = 1024 * 1024, RecursionLimit = 40 };
        object result = new { status = "unavailable" };
        try
        {
            var input = serializer.Deserialize<Dictionary<string, object>>(json);
            string from = ConfigValue(input, "origin"), to = ConfigValue(input, "destination");
            if (AmapPoint(from) && AmapPoint(to))
            {
                string key = (Environment.GetEnvironmentVariable("AMAP_WEB_SERVICE_KEY") ?? "").Trim();
                if (key.Length == 0)
                {
                    string path = ServiceConfigPath("transit.config.json", "PLANNER_TRANSIT_CONFIG");
                    if (File.Exists(path))
                    {
                        var config = serializer.Deserialize<Dictionary<string, object>>(File.ReadAllText(path, Utf8));
                        object settings;
                        if (config != null && config.TryGetValue("amapDirections", out settings)
                            && settings is Dictionary<string, object>) key = ConfigValue((Dictionary<string, object>)settings, "apiKey");
                    }
                }
                if (key.Length == 0) result = new { status = "unconfigured" };
                else
                {
                    var url = new Uri("https://restapi.amap.com/v3/direction/transit/integrated?city=021&cityd=021&strategy=0&extensions=all"
                        + "&key=" + Uri.EscapeDataString(key) + "&origin=" + Uri.EscapeDataString(from) + "&destination=" + Uri.EscapeDataString(to));
                    var response = GetAmapDirections(url);
                    if (response.Status >= 200 && response.Status < 300)
                    {
                        var payload = serializer.Deserialize<Dictionary<string, object>>(Utf8.GetString(response.Body));
                        object route;
                        if (payload != null && ConfigValue(payload, "status") == "1" && payload.TryGetValue("route", out route))
                            result = new { status = "ok", transits = ObjectRows(route as Dictionary<string, object>, "transits", 10) };
                    }
                }
            }
        }
        catch (Exception) { /* The comparison is optional; keep the local plan visible. */ }
        Write(stream, 200, Json, Utf8.GetBytes(serializer.Serialize(result)), false, false);
    }

    private UpstreamReply GetAmapDirections(Uri url)
    {
        if (File.Exists(WindowsCurl)) return SendWithCurl(url, null, null, 4);
        using (var cancellation = new CancellationTokenSource(TimeSpan.FromSeconds(4)))
        using (var response = client.GetAsync(url, cancellation.Token).GetAwaiter().GetResult())
            return new UpstreamReply { Status = (int)response.StatusCode,
                Body = response.Content.ReadAsByteArrayAsync().GetAwaiter().GetResult() };
    }

    private void HandleChat(Stream stream, string json)
    {
        var serializer = new JavaScriptSerializer { MaxJsonLength = BodyLimit, RecursionLimit = 20 };
        Dictionary<string, object> input;
        try { input = serializer.Deserialize<Dictionary<string, object>>(json); }
        catch (ArgumentException) { Error(stream, 400, "模型请求格式无效。"); return; }
        catch (InvalidOperationException) { Error(stream, 400, "模型请求格式无效。"); return; }
        object messages;
        if (input == null || !input.TryGetValue("messages", out messages) || !(messages is System.Collections.IList))
        {
            Error(stream, 400, "模型消息格式无效。");
            return;
        }
        ModelConfig config;
        try { config = ReadModelConfig(); }
        catch (Exception) { Error(stream, 503, "请检查本地 model.config.json 中的 JSON、接口地址和模型名。"); return; }
        if (config == null) { Error(stream, 503, "请先填写本地 model.config.json。"); return; }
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
                    Error(stream, 502, ProviderError(status, raw));
                    return;
                }
                object choices;
                if (reply == null || !reply.TryGetValue("choices", out choices) || !(choices is System.Collections.IList))
                {
                    Error(stream, 502, hasProviderError ? ProviderError(status, raw)
                        : "模型地址返回了网页或非 Chat Completions 响应。请检查 endpoint 路径。");
                    return;
                }
                Write(stream, 200, Json, upstream.Body, false, false);
                return;
            }
        }
        catch (OperationCanceledException) { Error(stream, 504, "连接模型超时。请检查网络或系统代理。"); }
        catch (TransportException error) { Error(stream, 502, error.Message); }
        catch (HttpRequestException error) { Error(stream, 502, NetworkError(error)); }
        catch (FormatException) { Error(stream, 400, "密钥格式不正确。"); }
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
        if (body != null) settings.Append("header = \"Content-Type: application/json\"\n");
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
        if (body != null) settings.Append("data-binary = ").Append(CurlValue(body)).Append('\n');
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

    private static string ServiceConfigPath(string filename, string variable)
    {
        string directory = AppDomain.CurrentDomain.BaseDirectory;
        string path = Environment.GetEnvironmentVariable(variable);
        if (String.IsNullOrWhiteSpace(path)) {
            path = Path.Combine(directory, filename);
            if (!File.Exists(path) && String.Equals(new DirectoryInfo(directory).Name, "outputs", StringComparison.OrdinalIgnoreCase))
                path = Path.GetFullPath(Path.Combine(directory, "..", "app", filename));
        }
        return path;
    }

    private static ModelConfig ReadModelConfig()
    {
        string path = ServiceConfigPath("model.config.json", "PLANNER_MODEL_CONFIG");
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

    private static void ModelStatus(Stream stream)
    {
        string model = "";
        string error = "";
        string planningMode = "";
        try {
            var config = ReadModelConfig();
            if (config != null) { model = config.Model; planningMode = config.PlanningMode; }
        }
        catch (Exception) { error = "模型配置格式无效，请检查 model.config.json。"; }
        string json = new JavaScriptSerializer().Serialize(new { model = model, error = error, planningMode = planningMode });
        Write(stream, 200, Json, Utf8.GetBytes(json), false, false);
    }

    private static void Error(Stream stream, int status, string message)
    {
        string body = new JavaScriptSerializer().Serialize(new { error = message });
        Write(stream, status, Json, Utf8.GetBytes(body), false, false);
    }

    private static void Write(Stream stream, int status, string type, byte[] body, bool head, bool gzip)
    {
        string reason = status == 200 ? "OK" : status == 204 ? "No Content" : "Request Failed";
        string headers = "HTTP/1.1 " + status + " " + reason + "\r\nConnection: close\r\nCache-Control: no-store\r\n"
            + "X-Content-Type-Options: nosniff\r\nReferrer-Policy: no-referrer\r\n"
            + "Content-Security-Policy: default-src 'self'; style-src 'self' 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'; form-action 'self'\r\n"
            + "Content-Type: " + type + "\r\nContent-Length: " + body.Length + "\r\n"
            + (gzip ? "Content-Encoding: gzip\r\n" : "") + "\r\n";
        try
        {
            byte[] prefix = Encoding.ASCII.GetBytes(headers);
            stream.Write(prefix, 0, prefix.Length);
            if (!head) stream.Write(body, 0, body.Length);
            stream.Flush();
        }
        catch (IOException) { }
    }

    public void Dispose()
    {
        listener.Stop();
        client.Dispose();
    }
}
