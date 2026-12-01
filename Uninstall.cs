using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Runtime.InteropServices;
using System.Windows.Forms;
using Microsoft.Win32;

namespace TouchCastUninstaller
{
    internal static class Program
    {
        [DllImport("dwmapi.dll")]
        private static extern int DwmSetWindowAttribute(IntPtr hwnd, int attr, ref int attrValue, int attrSize);

        [STAThread]
        private static void Main(string[] args)
        {
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);

            string installDir = AppDomain.CurrentDomain.BaseDirectory.TrimEnd('\\');
            if (args.Length > 0 && Directory.Exists(args[0]))
            {
                installDir = args[0].TrimEnd('\\');
            }

            using (var form = new UninstallForm(installDir))
            {
                Application.Run(form);
            }
        }

        internal static void EnableDarkTitleBar(IntPtr handle)
        {
            try
            {
                int val = 1;
                DwmSetWindowAttribute(handle, 20, ref val, sizeof(int));
            }
            catch { }
        }
    }

    internal sealed class UninstallForm : Form
    {
        private readonly string _installDir;

        public UninstallForm(string installDir)
        {
            _installDir = installDir;
            Text = "Uninstall TouchCast";
            FormBorderStyle = FormBorderStyle.FixedDialog;
            MaximizeBox = false;
            MinimizeBox = false;
            StartPosition = FormStartPosition.CenterScreen;
            ClientSize = new Size(440, 200);
            BackColor = Color.FromArgb(11, 17, 32);
            ForeColor = Color.FromArgb(248, 250, 252);
            Font = new Font("Segoe UI", 9.5f);

            var title = new Label
            {
                Text = "Uninstall TouchCast?",
                Font = new Font("Segoe UI Semibold", 13f),
                ForeColor = Color.FromArgb(248, 250, 252),
                Location = new Point(22, 20),
                AutoSize = true
            };

            var info = new Label
            {
                Text = "This will remove TouchCast from:\n" + _installDir + "\nand delete Desktop and Start Menu shortcuts.",
                ForeColor = Color.FromArgb(148, 163, 184),
                Location = new Point(22, 56),
                Size = new Size(396, 68)
            };

            var btnCancel = new Button
            {
                Text = "Cancel",
                FlatStyle = FlatStyle.Flat,
                BackColor = Color.FromArgb(30, 41, 59),
                ForeColor = Color.FromArgb(248, 250, 252),
                Size = new Size(100, 34),
                Location = new Point(210, 144)
            };
            btnCancel.FlatAppearance.BorderColor = Color.FromArgb(51, 65, 85);
            btnCancel.Click += (s, e) => Close();

            var btnUninstall = new Button
            {
                Text = "Uninstall",
                FlatStyle = FlatStyle.Flat,
                BackColor = Color.FromArgb(220, 38, 38),
                ForeColor = Color.White,
                Size = new Size(100, 34),
                Location = new Point(318, 144)
            };
            btnUninstall.FlatAppearance.BorderSize = 0;
            btnUninstall.Click += (s, e) => PerformUninstall();

            Controls.Add(title);
            Controls.Add(info);
            Controls.Add(btnCancel);
            Controls.Add(btnUninstall);

            Load += (s, e) => Program.EnableDarkTitleBar(Handle);
        }

        private void PerformUninstall()
        {
            try
            {
                foreach (var proc in Process.GetProcessesByName("TouchCast"))
                {
                    try
                    {
                        proc.Kill();
                        proc.WaitForExit(1500);
                    }
                    catch { }
                }

                string desktopLnk = Path.Combine(
                    Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory),
                    "TouchCast.lnk"
                );
                string startMenuLnk = Path.Combine(
                    Environment.GetFolderPath(Environment.SpecialFolder.Programs),
                    "TouchCast.lnk"
                );
                if (File.Exists(desktopLnk)) File.Delete(desktopLnk);
                if (File.Exists(startMenuLnk)) File.Delete(startMenuLnk);

                try
                {
                    Registry.CurrentUser.DeleteSubKeyTree(@"Software\Microsoft\Windows\CurrentVersion\Uninstall\TouchCast", false);
                }
                catch { }

                foreach (string fname in new[] {
                    "TouchCast.exe",
                    "LICENSE.txt",
                    "EULA.txt",
                    "THIRD_PARTY_NOTICES.txt",
                    "README.md",
                    "app_icon.ico"
                })
                {
                    string fp = Path.Combine(_installDir, fname);
                    if (File.Exists(fp)) File.Delete(fp);
                }

                string cleanupCmd = string.Format("/c ping 127.0.0.1 -n 2 >nul & rmdir /s /q \"{0}\"", _installDir);
                Process.Start(new ProcessStartInfo
                {
                    FileName = "cmd.exe",
                    Arguments = cleanupCmd,
                    CreateNoWindow = true,
                    UseShellExecute = false,
                    WindowStyle = ProcessWindowStyle.Hidden
                });

                MessageBox.Show(
                    "TouchCast has been uninstalled successfully.",
                    "Uninstall Complete",
                    MessageBoxButtons.OK,
                    MessageBoxIcon.Information
                );
                Close();
            }
            catch (Exception ex)
            {
                MessageBox.Show(
                    "Uninstall encountered an error:\n" + ex.Message,
                    "Uninstall Error",
                    MessageBoxButtons.OK,
                    MessageBoxIcon.Error
                );
            }
        }
    }
}
