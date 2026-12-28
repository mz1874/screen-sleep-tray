using System;
using System.Collections.Generic;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Runtime.InteropServices;
using System.Windows.Forms;
using Microsoft.Win32;

namespace ScreenSleepTray
{
    /// <summary>悬浮窗的选项，保存在注册表中。</summary>
    static class OverlaySettings
    {
        const string Key = @"Software\ScreenSleepTray";

        static int Read(string name, int fallback)
        {
            using (RegistryKey k = Registry.CurrentUser.OpenSubKey(Key))
            {
                object v = k == null ? null : k.GetValue(name);
                return v is int ? (int)v : fallback;
            }
        }

        static void Write(string name, int value)
        {
            using (RegistryKey k = Registry.CurrentUser.CreateSubKey(Key)) k.SetValue(name, value);
        }

        public static bool Visible { get { return Read("Overlay", 0) != 0; } set { Write("Overlay", value ? 1 : 0); } }
        public static bool Cpu { get { return Read("OverlayCpu", 1) != 0; } set { Write("OverlayCpu", value ? 1 : 0); } }
        public static bool Ram { get { return Read("OverlayRam", 1) != 0; } set { Write("OverlayRam", value ? 1 : 0); } }
        public static bool Gpu { get { return Read("OverlayGpu", 1) != 0; } set { Write("OverlayGpu", value ? 1 : 0); } }

        /// <summary>不透明度百分比，20–100。</summary>
        public static int Opacity
        {
            get { return Math.Max(20, Math.Min(100, Read("OverlayOpacity", 80))); }
            set { Write("OverlayOpacity", value); }
        }
    }

    /// <summary>屏幕右上角的使用率悬浮窗。始终置顶，不抢焦点，鼠标可以穿透。</summary>
    class OverlayForm : Form
    {
        const int RowHeight = 20, Pad = 8, ContentWidth = 150;

        readonly SystemUsage usage = new SystemUsage();
        readonly System.Windows.Forms.Timer timer = new System.Windows.Forms.Timer();
        readonly float scale;
        bool cpu, ram, gpu;

        public OverlayForm()
        {
            FormBorderStyle = FormBorderStyle.None;
            ShowInTaskbar = false;
            TopMost = true;
            StartPosition = FormStartPosition.Manual;
            AutoScaleMode = AutoScaleMode.None;
            BackColor = Color.FromArgb(24, 26, 32);
            DoubleBuffered = true;
            using (Graphics g = Graphics.FromHwnd(IntPtr.Zero)) scale = g.DpiX / 96f;
            Font = new Font("Segoe UI", 12 * scale, FontStyle.Regular, GraphicsUnit.Pixel);
            usage.Update();
            ApplySettings();
            timer.Interval = 1000;
            timer.Tick += delegate { usage.Update(); Place(); Invalidate(); };
            timer.Start();
        }

        protected override bool ShowWithoutActivation { get { return true; } }

        protected override CreateParams CreateParams
        {
            get
            {
                CreateParams p = base.CreateParams;
                // LAYERED | TRANSPARENT（鼠标穿透）| TOOLWINDOW（不出现在 Alt+Tab）| NOACTIVATE
                p.ExStyle |= 0x80000 | 0x20 | 0x80 | 0x8000000;
                return p;
            }
        }

        int S(int v) { return (int)Math.Round(v * scale); }

        public void ApplySettings()
        {
            cpu = OverlaySettings.Cpu;
            ram = OverlaySettings.Ram;
            gpu = OverlaySettings.Gpu;
            int rows = (cpu ? 1 : 0) + (ram ? 1 : 0) + (gpu ? 1 : 0);
            Size = new Size(S(ContentWidth + 2 * Pad), S(rows * RowHeight + 2 * Pad));
            using (GraphicsPath path = Rounded(new Rectangle(Point.Empty, Size), S(8)))
            {
                Region old = Region;
                Region = new Region(path);
                if (old != null) old.Dispose();
            }
            ApplyOpacity();
            Place();
            Invalidate();
        }

        [DllImport("user32.dll")]
        static extern bool SetLayeredWindowAttributes(IntPtr window, uint colorKey, byte alpha, uint flags);

        /// <summary>
        /// 不用 Form.Opacity：它在 100% 时不设置透明度属性，而带 LAYERED 样式的窗口没有该属性就完全不显示。
        /// </summary>
        void ApplyOpacity()
        {
            if (IsHandleCreated) SetLayeredWindowAttributes(Handle, 0, (byte)(OverlaySettings.Opacity * 255 / 100), 2);
        }

        protected override void OnHandleCreated(EventArgs e)
        {
            base.OnHandleCreated(e);
            ApplyOpacity();
        }

        void Place()
        {
            // 放在标题栏高度以下，不挡住最大化窗口的关闭按钮
            Rectangle area = Screen.PrimaryScreen.WorkingArea;
            Point p = new Point(area.Right - Width - S(12), area.Top + S(44));
            if (Location != p) Location = p;
        }

        protected override void OnPaint(PaintEventArgs e)
        {
            int y = S(Pad);
            if (cpu) DrawRow(e.Graphics, "CPU", usage.Cpu, ref y);
            if (ram) DrawRow(e.Graphics, "RAM", usage.Ram, ref y);
            if (gpu) DrawRow(e.Graphics, "GPU", usage.Gpu, ref y);
        }

        void DrawRow(Graphics g, string name, double? value, ref int y)
        {
            Rectangle row = new Rectangle(S(Pad), y, S(ContentWidth), S(RowHeight));
            const TextFormatFlags flags = TextFormatFlags.VerticalCenter | TextFormatFlags.NoPadding;
            TextRenderer.DrawText(g, name, Font, row, Color.FromArgb(190, 196, 208), flags);
            TextRenderer.DrawText(g, value == null ? "--" : Math.Round(value.Value) + "%", Font, row, Color.White, flags | TextFormatFlags.Right);

            Rectangle bar = new Rectangle(row.X + S(36), y + S(RowHeight) / 2 - S(3), S(74), S(6));
            using (Brush b = new SolidBrush(Color.FromArgb(62, 66, 78))) g.FillRectangle(b, bar);
            if (value != null)
            {
                Color c = value < 60 ? Color.FromArgb(74, 201, 126) : value < 85 ? Color.FromArgb(245, 190, 65) : Color.FromArgb(240, 88, 88);
                using (Brush b = new SolidBrush(c)) g.FillRectangle(b, bar.X, bar.Y, (int)Math.Round(bar.Width * value.Value / 100), bar.Height);
            }
            y += S(RowHeight);
        }

        static GraphicsPath Rounded(Rectangle r, int radius)
        {
            int d = radius * 2;
            GraphicsPath p = new GraphicsPath();
            p.AddArc(r.X, r.Y, d, d, 180, 90);
            p.AddArc(r.Right - d, r.Y, d, d, 270, 90);
            p.AddArc(r.Right - d, r.Bottom - d, d, d, 0, 90);
            p.AddArc(r.X, r.Bottom - d, d, d, 90, 90);
            p.CloseFigure();
            return p;
        }

        protected override void Dispose(bool disposing)
        {
            if (disposing) { timer.Dispose(); usage.Dispose(); }
            base.Dispose(disposing);
        }
    }
}
