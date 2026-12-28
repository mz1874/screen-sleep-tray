using System;
using System.Collections.Generic;
using System.Drawing;
using System.Reflection;
using System.Threading;
using System.Windows.Forms;
using Microsoft.Win32;

[assembly: AssemblyTitle("Screen Sleep Tray")]
[assembly: AssemblyProduct("Screen Sleep Tray")]
[assembly: AssemblyVersion("1.5.0.0")]

namespace ScreenSleepTray
{
    static class Program
    {
        public static string AppName { get { return Lang.T("app_name"); } }

        [STAThread]
        static void Main(string[] args)
        {
            if (Array.IndexOf(args, "--mcp") >= 0) { McpServer.Run(); return; }

            Lang.Init();
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            bool first;
            using (Mutex mutex = new Mutex(true, "ScreenSleepTray.SingleInstance", out first))
            {
                if (!first)
                {
                    MessageBox.Show(Lang.T("running"), AppName);
                    return;
                }
                Application.Run(new TrayContext());
            }
        }

        public static Icon LoadIcon(Size size)
        {
            return new Icon(Assembly.GetExecutingAssembly().GetManifestResourceStream("app.ico"), size);
        }

        public static void ShowError(Exception e)
        {
            MessageBox.Show(Lang.T("failed", e.Message), AppName, MessageBoxButtons.OK, MessageBoxIcon.Warning);
        }
    }

    class TrayContext : ApplicationContext
    {
        const string RunKey = @"Software\Microsoft\Windows\CurrentVersion\Run";
        const string RunName = "ScreenSleepTray";
        static readonly uint[] PresetMinutes = { 1, 2, 3, 5, 10, 15, 30, 60, 120, 0 };

        static readonly Dictionary<string, int> Backgrounds = new Dictionary<string, int> {
            { "bg_dark", 0x181A20 }, { "bg_black", 0x000000 }, { "bg_white", 0xF5F6F8 },
            { "bg_blue", 0x12305C }, { "bg_green", 0x123D2E }, { "bg_purple", 0x35204F }
        };

        readonly NotifyIcon tray = new NotifyIcon();
        readonly ContextMenuStrip menu = new ContextMenuStrip();
        SettingsForm form;
        int tipTime;
        OverlayForm overlay;

        public TrayContext()
        {
            menu.Items.Add("…");                       // 空菜单首次不会弹出，先占位
            menu.Opening += delegate { BuildMenu(); };
            tray.Icon = Program.LoadIcon(SystemInformation.SmallIconSize);
            tray.ContextMenuStrip = menu;
            tray.MouseClick += delegate(object s, MouseEventArgs e)
            {
                if (e.Button == MouseButtons.Left) ShowForm();
            };
            UpdateTip();
            tray.Visible = true;
            // 设置可能被 MCP 或系统设置改动，鼠标移到图标上时才刷新提示，平时不占用 CPU
            tray.MouseMove += delegate { if (Environment.TickCount - tipTime > 1000) UpdateTip(); };
            ApplyOverlay();
        }

        void UpdateTip()
        {
            string text;
            tipTime = Environment.TickCount;
            try
            {
                Source s = PowerSettings.CurrentSource;
                text = Lang.T("tip", PowerSettings.Format(PowerSettings.Get(Timeout.ScreenOff, s)),
                              PowerSettings.Format(PowerSettings.Get(Timeout.Sleep, s)),
                              Lang.T(s == Source.AC ? "ac" : "battery"));
                if (text.Length > 63) text = text.Substring(0, 63);   // NotifyIcon 的长度上限
            }
            catch (Exception) { text = Program.AppName; }
            if (tray.Text != text) tray.Text = text;
        }

        void BuildMenu()
        {
            while (menu.Items.Count > 0) menu.Items[0].Dispose();
            try
            {
                AddSource(Source.AC, "ac");
                if (PowerSettings.HasBattery) AddSource(Source.Battery, "battery");
            }
            catch (Exception e) { menu.Items.Add(Lang.T("failed", e.Message)).Enabled = false; }

            menu.Items.Add(Lang.T("custom"), null, delegate { ShowForm(); });
            menu.Items.Add(new ToolStripSeparator());
            ToolStripMenuItem auto = new ToolStripMenuItem(Lang.T("autostart"));
            auto.Checked = AutoStart;
            auto.Click += delegate
            {
                try { AutoStart = !AutoStart; } catch (Exception e) { Program.ShowError(e); }
            };
            menu.Items.Add(auto);
            menu.Items.Add(Lang.T("copy_mcp"), null, delegate { CopyMcpConfig(); });
            AddOverlayMenu();
            AddLanguages();
            menu.Items.Add(new ToolStripSeparator());
            menu.Items.Add(Lang.T("exit"), null, delegate { ExitThread(); });
        }

        void AddOverlayMenu()
        {
            ToolStripMenuItem parent = new ToolStripMenuItem(Lang.T("overlay"));
            AddOverlayOption(parent, Lang.T("overlay_show"), OverlaySettings.Visible,
                delegate { OverlaySettings.Visible = !OverlaySettings.Visible; });
            parent.DropDownItems.Add(new ToolStripSeparator());
            // 悬浮窗没打开时点某一项，表示想看这一项：打开悬浮窗，而不是悄悄把它关掉
            bool visible = OverlaySettings.Visible;
            AddOverlayOption(parent, Lang.T("cpu"), OverlaySettings.Cpu,
                delegate { OverlaySettings.Cpu = !visible || !OverlaySettings.Cpu; OverlaySettings.Visible = true; });
            AddOverlayOption(parent, Lang.T("ram"), OverlaySettings.Ram,
                delegate { OverlaySettings.Ram = !visible || !OverlaySettings.Ram; OverlaySettings.Visible = true; });
            AddOverlayOption(parent, Lang.T("gpu"), OverlaySettings.Gpu,
                delegate { OverlaySettings.Gpu = !visible || !OverlaySettings.Gpu; OverlaySettings.Visible = true; });
            parent.DropDownItems.Add(new ToolStripSeparator());

            int now = OverlaySettings.Opacity;
            ToolStripMenuItem opacity = new ToolStripMenuItem(Lang.T("menu_item_shared", Lang.T("opacity"), now + "%"));
            for (int p = 100; p >= 20; p -= 10)
            {
                int percent = p;
                AddOverlayOption(opacity, percent + "%", percent == now, delegate { OverlaySettings.Opacity = percent; });
            }
            parent.DropDownItems.Add(opacity);
            AddBackgrounds(parent);
            parent.DropDownItems.Add(new ToolStripSeparator());
            AddOverlayOption(parent, Lang.T("move"), OverlaySettings.Movable,
                delegate { OverlaySettings.Movable = !OverlaySettings.Movable; });
            AddOverlayOption(parent, Lang.T("reset_pos"), false, delegate { OverlaySettings.Position = null; });
            menu.Items.Add(parent);
        }

        void AddBackgrounds(ToolStripMenuItem parent)
        {
            ToolStripMenuItem colors = new ToolStripMenuItem(Lang.T("background"));
            int now = OverlaySettings.Background.ToArgb();
            bool preset = false;
            foreach (KeyValuePair<string, int> b in Backgrounds)
            {
                Color color = Color.FromArgb(255, Color.FromArgb(b.Value));
                preset |= color.ToArgb() == now;
                AddOverlayOption(colors, Lang.T(b.Key), color.ToArgb() == now, delegate { OverlaySettings.Background = color; });
            }
            AddOverlayOption(colors, Lang.T("bg_custom"), !preset, delegate
            {
                using (ColorDialog d = new ColorDialog { FullOpen = true, Color = OverlaySettings.Background })
                    if (d.ShowDialog() == DialogResult.OK) OverlaySettings.Background = d.Color;
            });
            parent.DropDownItems.Add(colors);
        }

        void AddOverlayOption(ToolStripMenuItem parent, string text, bool isChecked, MethodInvoker change)
        {
            ToolStripMenuItem item = new ToolStripMenuItem(text);
            item.Checked = isChecked;
            item.Click += delegate
            {
                try { change(); ApplyOverlay(); } catch (Exception e) { Program.ShowError(e); }
            };
            parent.DropDownItems.Add(item);
        }

        void ApplyOverlay()
        {
            bool show = OverlaySettings.Visible && (OverlaySettings.Cpu || OverlaySettings.Ram || OverlaySettings.Gpu);
            if (!show)
            {
                if (overlay != null) overlay.Dispose();
                overlay = null;
            }
            else if (overlay != null) overlay.ApplySettings();
            else
            {
                overlay = new OverlayForm();
                overlay.Show();
            }
        }

        void AddLanguages()
        {
            ToolStripMenuItem parent = new ToolStripMenuItem(Lang.T("language"));
            string choice = Lang.Choice;
            AddLanguage(parent, Lang.T("auto"), null, choice);
            foreach (string code in Lang.Codes) AddLanguage(parent, Lang.NameOf(code), code, choice);
            menu.Items.Add(parent);
        }

        void AddLanguage(ToolStripMenuItem parent, string text, string code, string choice)
        {
            ToolStripMenuItem item = new ToolStripMenuItem(text);
            item.Checked = code == choice;
            item.Click += delegate
            {
                try { Lang.Choice = code; } catch (Exception e) { Program.ShowError(e); return; }
                if (form != null) form.Close();       // 重新打开时使用新语言
                UpdateTip();
            };
            parent.DropDownItems.Add(item);
        }

        void AddSource(Source source, string label)
        {
            AddTimeout(Timeout.ScreenOff, source, Lang.T(label), Lang.T("screen_off"));
            AddTimeout(Timeout.Sleep, source, Lang.T(label),
                PowerSettings.SleepSupported ? Lang.T("sleep") : Lang.T("unsupported", Lang.T("sleep")));
            menu.Items.Add(new ToolStripSeparator());
        }

        void AddTimeout(Timeout what, Source source, string power, string label)
        {
            uint now = PowerSettings.Get(what, source);
            ToolStripMenuItem parent = new ToolStripMenuItem(Lang.T("menu_item", power, label, PowerSettings.Format(now)));
            foreach (uint minutes in PresetMinutes)
            {
                uint seconds = minutes * 60;
                ToolStripMenuItem item = new ToolStripMenuItem(PowerSettings.Format(seconds));
                item.Checked = seconds == now;
                item.Click += delegate
                {
                    try { PowerSettings.Set(what, source, seconds); UpdateTip(); }
                    catch (Exception e) { Program.ShowError(e); }
                };
                parent.DropDownItems.Add(item);
            }
            menu.Items.Add(parent);
        }

        void ShowForm()
        {
            if (form != null) { form.Activate(); return; }
            try { form = new SettingsForm(); }
            catch (Exception e) { Program.ShowError(e); return; }
            form.FormClosed += delegate { form.Dispose(); form = null; UpdateTip(); };
            form.Show();
            form.Activate();
        }

        static string RunCommand { get { return "\"" + Application.ExecutablePath + "\""; } }

        static bool AutoStart
        {
            get
            {
                using (RegistryKey k = Registry.CurrentUser.OpenSubKey(RunKey))
                    return k != null && string.Equals(k.GetValue(RunName) as string, RunCommand, StringComparison.OrdinalIgnoreCase);
            }
            set
            {
                using (RegistryKey k = Registry.CurrentUser.CreateSubKey(RunKey))
                {
                    if (value) k.SetValue(RunName, RunCommand);
                    else k.DeleteValue(RunName, false);
                }
            }
        }

        void CopyMcpConfig()
        {
            string path = "\"" + Application.ExecutablePath.Replace("\\", "\\\\") + "\"";
            string config = "{\r\n  \"mcpServers\": {\r\n    \"screen-sleep\": {\r\n      \"command\": " + path
                          + ",\r\n      \"args\": [\"--mcp\"]\r\n    }\r\n  }\r\n}";
            try
            {
                Clipboard.SetText(config);
                tray.ShowBalloonTip(3000, Program.AppName, Lang.T("copied"), ToolTipIcon.Info);
            }
            catch (Exception e) { Program.ShowError(e); }
        }

        protected override void ExitThreadCore()
        {
            if (overlay != null) overlay.Dispose();
            tray.Visible = false;
            tray.Dispose();
            base.ExitThreadCore();
        }
    }

    class SettingsForm : Form
    {
        class Field
        {
            public Timeout What;
            public Source Source;
            public NumericUpDown Box;
            public decimal Original;
        }

        readonly List<Field> fields = new List<Field>();

        public SettingsForm()
        {
            SuspendLayout();
            AutoScaleDimensions = new SizeF(96, 96);
            AutoScaleMode = AutoScaleMode.Dpi;
            Font = SystemFonts.MessageBoxFont;
            Text = Program.AppName;
            Icon = Program.LoadIcon(SystemInformation.IconSize);
            FormBorderStyle = FormBorderStyle.FixedDialog;
            MaximizeBox = MinimizeBox = false;
            TopMost = true;
            StartPosition = FormStartPosition.Manual;

            bool battery = PowerSettings.HasBattery;
            int width = battery ? 330 : 230;
            AddLabel(Lang.T("ac"), 110, 16);
            if (battery) AddLabel(Lang.T("battery"), 220, 16);
            AddLabel(Lang.T("screen_off"), 20, 47);
            AddLabel(Lang.T("sleep"), 20, 83);
            AddField(Timeout.ScreenOff, Source.AC, 110, 44);
            AddField(Timeout.Sleep, Source.AC, 110, 80);
            if (battery)
            {
                AddField(Timeout.ScreenOff, Source.Battery, 220, 44);
                AddField(Timeout.Sleep, Source.Battery, 220, 80);
            }
            AddLabel(Lang.T("hint"), 20, 118).ForeColor = SystemColors.GrayText;

            Button ok = new Button { Text = Lang.T("save"), Bounds = new Rectangle(width - 180, 148, 76, 28) };
            Button cancel = new Button { Text = Lang.T("cancel"), Bounds = new Rectangle(width - 96, 148, 76, 28) };
            ok.Click += delegate { Save(); };
            cancel.Click += delegate { Close(); };
            Controls.Add(ok);
            Controls.Add(cancel);
            AcceptButton = ok;
            CancelButton = cancel;
            ClientSize = new Size(width, 190);
            ResumeLayout(true);
        }

        protected override void OnLoad(EventArgs e)
        {
            base.OnLoad(e);
            Rectangle area = Screen.PrimaryScreen.WorkingArea;
            Location = new Point(area.Right - Width - 12, area.Bottom - Height - 12);
        }

        Label AddLabel(string text, int x, int y)
        {
            Label l = new Label { Text = text, AutoSize = true, Location = new Point(x, y) };
            Controls.Add(l);
            return l;
        }

        void AddField(Timeout what, Source source, int x, int y)
        {
            uint seconds = PowerSettings.Get(what, source);
            decimal minutes = Math.Round(seconds / 60m, 1);
            NumericUpDown box = new NumericUpDown();
            box.Bounds = new Rectangle(x, y, 90, 25);
            box.Maximum = Math.Max(1440, minutes);
            box.DecimalPlaces = minutes == Math.Truncate(minutes) ? 0 : 1;
            box.Value = minutes;
            Controls.Add(box);
            fields.Add(new Field { What = what, Source = source, Box = box, Original = box.Value });
        }

        void Save()
        {
            try
            {
                foreach (Field f in fields)
                {
                    if (f.Box.Value == f.Original) continue;   // 只写入改动过的项
                    // 与 MCP 一致：非 0 时至少 1 分钟，避免屏幕几秒就熄灭
                    decimal minutes = f.Box.Value == 0 ? 0 : Math.Max(1, f.Box.Value);
                    PowerSettings.Set(f.What, f.Source, (uint)Math.Round(minutes * 60));
                }
                Close();
            }
            catch (Exception e) { Program.ShowError(e); }
        }
    }
}
