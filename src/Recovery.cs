using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.IO.Compression;
using System.Reflection;
using System.Text;
using System.Threading.Tasks;
using System.Windows.Forms;

internal sealed class RecoveryForm : Form
{
    private readonly Button run = new Button();
    private readonly TextBox status = new TextBox();
    private bool busy;

    private RecoveryForm()
    {
        Text = "Gale Slash Save Recovery 1.1.0";
        Font = new Font("Segoe UI", 10);
        StartPosition = FormStartPosition.CenterScreen;
        ClientSize = new Size(635, 235);
        MinimumSize = Size;
        status.Multiline = true;
        status.ReadOnly = true;
        status.BorderStyle = BorderStyle.None;
        status.BackColor = SystemColors.Control;
        status.ScrollBars = ScrollBars.Vertical;
        status.SetBounds(18, 18, 598, 143);
        status.Anchor = AnchorStyles.Top | AnchorStyles.Left | AnchorStyles.Right | AnchorStyles.Bottom;
        status.Text = "Close Crimson Desert before scanning. The tool checks manual saves and autosaves for all local game accounts.\r\n\r\nThe tool checks Damiane's fist and its saved references. It backs up affected slots before applying a verified repair. See Results.txt for each slot.";
        run.Text = "Scan and Repair";
        run.SetBounds(18, 175, 194, 43);
        run.Anchor = AnchorStyles.Left | AnchorStyles.Bottom;
        run.Click += StartScan;
        Controls.Add(status);
        Controls.Add(run);
        AcceptButton = run;
        FormClosing += (s, e) => { if (busy) e.Cancel = true; };
    }

    private static string Execute(Action<string> progress)
    {
        string root = Path.Combine(Path.GetTempPath(), "GaleRecovery-" + Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(root);
        try
        {
            using (Stream embedded = Assembly.GetExecutingAssembly().GetManifestResourceStream("engine.zip"))
            using (var engine = new ZipArchive(embedded, ZipArchiveMode.Read))
            {
                foreach (var file in engine.Entries)
                {
                    string path = Path.GetFullPath(Path.Combine(root, file.FullName));
                    if (!path.StartsWith(root + Path.DirectorySeparatorChar, StringComparison.OrdinalIgnoreCase))
                        throw new InvalidDataException("An embedded file has an invalid path.");
                    Directory.CreateDirectory(Path.GetDirectoryName(path));
                    using (var src = file.Open())
                    using (var dst = new FileStream(path, FileMode.CreateNew, FileAccess.Write))
                        src.CopyTo(dst);
                }
            }
            var info = new ProcessStartInfo(Path.Combine(root, "runtime", "python.exe"), "-B -u -X utf8 scan.py");
            info.WorkingDirectory = root;
            info.UseShellExecute = false;
            info.CreateNoWindow = true;
            info.RedirectStandardOutput = true;
            info.RedirectStandardError = true;
            info.StandardOutputEncoding = Encoding.UTF8;
            info.StandardErrorEncoding = Encoding.UTF8;
            using (var process = Process.Start(info))
            {
                var stderr = process.StandardError.ReadToEndAsync();
                var report = new List<string>();
                bool finished = false;
                string line;
                while ((line = process.StandardOutput.ReadLine()) != null)
                {
                    if (line == "RESULT" || line == "ERROR") finished = true;
                    else if (finished) report.Add(line);
                    else progress(line);
                }
                process.WaitForExit();
                string error = stderr.GetAwaiter().GetResult();
                if (!finished || report.Count == 0 || (process.ExitCode != 0 && error.Length > 0))
                    throw new IOException("The recovery engine stopped unexpectedly. " + error);
                return String.Join(Environment.NewLine, report);
            }
        }
        finally
        {
            // Only this process creates this randomly named directory.
            try { Directory.Delete(root, true); } catch (IOException) { } catch (UnauthorizedAccessException) { }
        }
    }

    private async void StartScan(object sender, EventArgs args)
    {
        if (busy) return;
        busy = true;
        run.Enabled = false;
        status.Text = "Looking for save folders...";
        var progress = new Progress<string>(text => status.Text = text);
        try { status.Text = await Task.Run(() => Execute(((IProgress<string>)progress).Report)); }
        catch (Exception ex) { status.Text = "Recovery could not run.\r\n" + ex.Message; }
        finally { busy = false; run.Enabled = true; }
    }

    [STAThread]
    private static void Main()
    {
        Application.EnableVisualStyles();
        Application.SetCompatibleTextRenderingDefault(false);
        Application.Run(new RecoveryForm());
    }
}
