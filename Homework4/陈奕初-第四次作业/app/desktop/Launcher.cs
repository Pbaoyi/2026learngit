using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.IO.Compression;
using System.Net;
using System.Reflection;
using System.Runtime.Versioning;
using System.Text;
using System.Web.Script.Serialization;
using System.Windows.Forms;

[assembly: TargetFramework(".NETFramework,Version=v4.8")]

internal static class Launcher
{
    [STAThread]
    private static void Main()
    {
        AppContext.SetSwitch("Switch.System.Windows.Forms.DoNotScaleForDpiChanges", false);
        Application.EnableVisualStyles();
        Application.SetCompatibleTextRenderingDefault(false);
        ServicePointManager.SecurityProtocol = SecurityProtocolType.SystemDefault;
        using (var window = new PlannerWindow())
            Application.Run(window);
    }
}

internal sealed class PlannerEngine : IDisposable
{
    private readonly string directory = Path.Combine(Path.GetTempPath(), "shmetro-" + Guid.NewGuid().ToString("N"));
    private readonly JavaScriptSerializer json = new JavaScriptSerializer { MaxJsonLength = 32 * 1024 * 1024 };
    private readonly object requests = new object();
    private Process process;
    private StreamWriter input;

    internal string DataDirectory { get { return Path.Combine(directory, "data"); } }

    internal void Start()
    {
        using (var archive = Assembly.GetExecutingAssembly().GetManifestResourceStream("planner.assets"))
        using (var zip = new ZipArchive(archive, ZipArchiveMode.Read))
            foreach (var entry in zip.Entries)
            {
                string path = Path.Combine(directory, entry.FullName.Replace('/', Path.DirectorySeparatorChar));
                Directory.CreateDirectory(Path.GetDirectoryName(path));
                entry.ExtractToFile(path);
            }

        var start = new ProcessStartInfo(Path.Combine(directory, "node.exe"), "app/desktop/engine.mjs") {
            WorkingDirectory = directory, UseShellExecute = false, CreateNoWindow = true,
            RedirectStandardInput = true, RedirectStandardOutput = true, RedirectStandardError = true,
            StandardOutputEncoding = Encoding.UTF8, StandardErrorEncoding = Encoding.UTF8
        };
        start.EnvironmentVariables.Remove("NODE_OPTIONS");
        start.EnvironmentVariables.Remove("NODE_PATH");
        start.EnvironmentVariables.Remove("NODE_V8_COVERAGE");
        process = Process.Start(start);
        process.BeginErrorReadLine();
        input = new StreamWriter(process.StandardInput.BaseStream, new UTF8Encoding(false)) { AutoFlush = true };
    }

    internal object Request(ModelClient model, string operation, object data)
    {
        lock (requests) return Exchange(model, operation, data);
    }

    private object Exchange(ModelClient model, string operation, object data)
    {
        input.WriteLine(json.Serialize(new { operation = operation, data = data }));
        for (;;)
        {
            string reply = process.StandardOutput.ReadLine();
            if (reply == null) throw new InvalidOperationException("本地寻路进程已停止。请重新打开程序。");
            var packet = JsonValue.Map(json.DeserializeObject(reply));
            var chat = packet.Value("chat");
            if (chat != null)
            {
                try { input.WriteLine(json.Serialize(new { reply = model.Complete(chat) })); }
                catch (Exception error) { input.WriteLine(json.Serialize(new { error = error.Message })); }
                continue;
            }
            if (packet.Value("error") != null) throw new InvalidOperationException(packet.Text("error"));
            return packet.Value("result");
        }
    }

    public void Dispose()
    {
        if (process != null)
        {
            try
            {
                if (input != null) input.Dispose();
                if (!process.WaitForExit(1000)) { process.Kill(); process.WaitForExit(1000); }
            }
            catch (InvalidOperationException) { }
            catch (IOException) { }
            finally { process.Dispose(); }
        }
        try { if (Directory.Exists(directory)) Directory.Delete(directory, true); }
        catch (IOException) { }
        catch (UnauthorizedAccessException) { }
    }
}

internal static class JsonValue
{
    internal static Dictionary<string, object> Map(object value) { return (Dictionary<string, object>)value; }
    internal static object Value(this Dictionary<string, object> packet, string key)
    {
        object value;
        return packet.TryGetValue(key, out value) ? value : null;
    }
    internal static string Text(this Dictionary<string, object> packet, string key)
    { return Convert.ToString(packet.Value(key)); }
    internal static int Int(this Dictionary<string, object> packet, string key)
    { return Convert.ToInt32(packet.Value(key)); }
    internal static object[] Array(this Dictionary<string, object> packet, string key)
    { return packet.Value(key) as object[] ?? new object[0]; }
}
