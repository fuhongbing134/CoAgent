// Build with the .NET Framework x64 compiler. No installer framework or downloader.
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.IO.Compression;
using System.Reflection;
using System.Security.Cryptography;
using System.Windows.Forms;

class StandaloneSetup {
    private const string ExpectedHash = "__PAYLOAD_SHA256__";
    private static readonly List<string> Created = new List<string>();

    static string Destination(string root, string name) {
        string path = Path.GetFullPath(Path.Combine(root, name));
        if (!path.StartsWith(root + "\\", StringComparison.OrdinalIgnoreCase) ||
             name.Contains(":") || name.Contains("\\") || name.Contains(".."))
            throw new InvalidDataException();
        return path;
    }

    static void EnsureFolder(string root, string path) {
        if (path != root) EnsureFolder(root, Path.GetDirectoryName(path));
        if (!Directory.Exists(path)) {
            Directory.CreateDirectory(path);
            Created.Add(path);
        }
        if ((File.GetAttributes(path) & FileAttributes.ReparsePoint) != 0)
            throw new InvalidDataException();
    }

    static void Extract(string root) {
        using (var input = Assembly.GetExecutingAssembly().GetManifestResourceStream("app.zip")) {
            using (var sha = SHA256.Create()) {
                if (BitConverter.ToString(sha.ComputeHash(input)).Replace("-", "") != ExpectedHash)
                    throw new InvalidDataException();
            }
            input.Position = 0;
            using (var zip = new ZipArchive(input, ZipArchiveMode.Read)) {
                long remaining = 225L * 1024 * 1024;
                if (zip.Entries.Count > 3100) throw new InvalidDataException();
                foreach (var entry in zip.Entries) {
                    remaining -= entry.Length;
                    if (entry.Length > 20L * 1024 * 1024 || remaining < 0)
                        throw new InvalidDataException();
                    string target = Destination(root, entry.FullName);
                    EnsureFolder(root, Path.GetDirectoryName(target));
                    using (var output = new FileStream(target, FileMode.CreateNew, FileAccess.Write)) {
                        Created.Add(target);
                        using (var source = entry.Open()) source.CopyTo(output);
                        if (output.Length != entry.Length) throw new InvalidDataException();
                    }
                }
            }
        }
    }

    static int Run(string root, bool check) {
        string entry = check ? "setup.pyw --check-package" : "setup.pyw";
        var start = new ProcessStartInfo(Path.Combine(root, "app\\runtime\\pythonw.exe"),
                                          "-I -B -X utf8 " + entry);
        start.WorkingDirectory = root;
        start.UseShellExecute = false;
        start.CreateNoWindow = true;
        start.EnvironmentVariables["PATH"] = Environment.SystemDirectory;
        using (var child = Process.Start(start)) {
            child.WaitForExit();
            return child.ExitCode;
        }
    }

    [STAThread]
    static int Main(string[] args) {
        bool check = args.Length == 1 && args[0] == "--check-package";
        if (args.Length != 0 && !check) return 2;
        string root = Path.Combine(Path.GetTempPath(), "CA-" + Guid.NewGuid().ToString("N").Substring(0, 16));
        try {
            if (Directory.Exists(root)) throw new IOException();
            Extract(root);
            return Run(root, check);
        } catch (Exception) {
            if (!check) MessageBox.Show("未能展开或启动安装程序。请核对可信来源、磁盘空间及 Windows 系统组件。",
                                       "CoAgent", MessageBoxButtons.OK, MessageBoxIcon.Warning);
            return 1;
        } finally {
            Created.Reverse();
            foreach (string path in Created) {
                try {
                    if (Directory.Exists(path)) Directory.Delete(path, false);
                    else File.Delete(path);
                } catch (IOException) { }
                  catch (UnauthorizedAccessException) { }
            }
        }
    }
}
