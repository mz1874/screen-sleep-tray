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

        /// <summary>是否可以用鼠标拖动；关闭时鼠标穿透。</summary>
        public static bool Movable { get { return Read("OverlayMovable", 0) != 0; } set { Write("OverlayMovable", value ? 1 : 0); } }

        public static readonly Color DefaultBackground = Color.FromArgb(24, 26, 32);

        public static Color Background
        {
            get { return Color.FromArgb(255, Color.FromArgb(Read("OverlayBackground", DefaultBackground.ToArgb()))); }
            set { Write("OverlayBackground", value.ToArgb() & 0xFFFFFF); }
        }

        /// <summary>左上角的屏幕坐标；null 表示默认的右上角。</summary>
        public static Point? Position
        {
            get
            {
                int x = Read("OverlayX", int.MinValue), y = Read("OverlayY", int.MinValue);
                return x == int.MinValue || y == int.MinValue ? (Point?)null : new Point(x, y);
            }
            set
            {
                if (value != null) { Write("OverlayX", value.Value.X); Write("OverlayY", value.Value.Y); return; }
                using (RegistryKey k = Registry.CurrentUser.CreateSubKey(Key))
                {
                    k.DeleteValue("OverlayX", false);
                    k.DeleteValue("OverlayY", false);
                }
            }
        }
    }

    /// <summary>使用率悬浮窗，默认在屏幕右上角。始终置顶，不抢焦点；未开启拖动时鼠标可以穿透。</summary>
    class OverlayForm : Form
    {
        const int RowHeight = 20, Pad = 8, ContentWidth = 150;

        readonly SystemUsage usage = new SystemUsage();
        readonly System.Windows.Forms.Timer timer = new System.Windows.Forms.Timer();
        readonly float scale;
        bool cpu, ram, gpu, movable;
        Color label, value, track;
        Point? position;            // 用户拖到的位置
        Point grab;                 // 按下鼠标时在窗口内的位置
        int ticks;
        string shown;               // 当前画面上的数字，没变化就不重画

        public OverlayForm()
        {
            FormBorderStyle = FormBorderStyle.None;
            ShowInTaskbar = false;
            TopMost = true;
            StartPosition = FormStartPosition.Manual;
            AutoScaleMode = AutoScaleMode.None;
            DoubleBuffered = true;
            using (Graphics g = Graphics.FromHwnd(IntPtr.Zero)) scale = g.DpiX / 96f;
            Font = new Font("Segoe UI", 12 * scale, FontStyle.Regular, GraphicsUnit.Pixel);
            ApplySettings();
            Tick();
            timer.Interval = 1000;
            timer.Tick += delegate { Tick(); };
            timer.Start();
        }

        protected override bool ShowWithoutActivation { get { return true; } }

        protected override CreateParams CreateParams
        {
            get
            {
                CreateParams p = base.CreateParams;
                // LAYERED | TRANSPARENT（鼠标穿透）| TOOLWINDOW（不出现在 Alt+Tab）| NOACTIVATE
                p.ExStyle |= 0x80000 | (movable ? 0 : 0x20) | 0x80 | 0x8000000;
                return p;
            }
        }

        int S(int v) { return (int)Math.Round(v * scale); }

        public void ApplySettings()
        {
            cpu = OverlaySettings.Cpu;
            ram = OverlaySettings.Ram;
            gpu = OverlaySettings.Gpu;
            position = OverlaySettings.Position;
            movable = OverlaySettings.Movable;
            Cursor = movable ? Cursors.SizeAll : Cursors.Default;
            if (IsHandleCreated) UpdateStyles();
            BackColor = OverlaySettings.Background;
            label = Blend(0.72);
            value = Blend(1);
            track = Blend(0.17);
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
            Invalidate();      // 不在这里采样：离上次太近，CPU 数值会乱跳
        }

        /// <summary>背景色与前景色（深色背景用白，浅色背景用黑）按比例混合。</summary>
        Color Blend(double amount)
        {
            Color b = BackColor;
            int f = 0.299 * b.R + 0.587 * b.G + 0.114 * b.B < 140 ? 255 : 0;
            return Color.FromArgb((int)(b.R + (f - b.R) * amount), (int)(b.G + (f - b.G) * amount), (int)(b.B + (f - b.B) * amount));
        }

        void Tick()
        {
            // 读取显卡的开销占大头，拿到数据后每 2 秒才读一次
            ticks++;
            usage.Update(gpu && (usage.Gpu == null || ticks % 2 == 0));
            if (!Capture) Place();
            string now = Percent(usage.Cpu) + Percent(usage.Ram) + Percent(usage.Gpu);
            if (now == shown) return;
            shown = now;
            Invalidate();
        }

        static string Percent(double? v) { return v == null ? "--" : Math.Round(v.Value) + "%"; }

        protected override void OnMouseDown(MouseEventArgs e)
        {
            if (movable && e.Button == MouseButtons.Left) grab = e.Location;
            base.OnMouseDown(e);
        }

        protected override void OnMouseMove(MouseEventArgs e)
        {
            if (movable && Capture)
            {
                Point p = new Point(Left + e.X - grab.X, Top + e.Y - grab.Y);
                if (p != Location) { position = p; Place(); }
            }
            base.OnMouseMove(e);
        }

        protected override void OnMouseUp(MouseEventArgs e)
        {
            if (movable && e.Button == MouseButtons.Left && position != null) OverlaySettings.Position = position = Location;
            base.OnMouseUp(e);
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
            Rectangle area;
            Point p;
            if (position == null)
            {
                // 放在标题栏高度以下，不挡住最大化窗口的关闭按钮
                area = Screen.PrimaryScreen.WorkingArea;
                p = new Point(area.Right - Width - S(12), area.Top + S(44));
            }
            else
            {
                // 显示器被拔掉或分辨率变小时，移到最近的屏幕内；保存的位置不变
                area = Screen.FromRectangle(new Rectangle(position.Value, Size)).WorkingArea;
                p = new Point(Math.Max(area.Left, Math.Min(position.Value.X, area.Right - Width)),
                              Math.Max(area.Top, Math.Min(position.Value.Y, area.Bottom - Height)));
            }
            if (Location != p) Location = p;
        }

        protected override void OnPaint(PaintEventArgs e)
        {
            int y = S(Pad);
            if (cpu) DrawRow(e.Graphics, "CPU", usage.Cpu, ref y);
            if (ram) DrawRow(e.Graphics, "RAM", usage.Ram, ref y);
            if (gpu) DrawRow(e.Graphics, "GPU", usage.Gpu, ref y);
        }

        void DrawRow(Graphics g, string name, double? percent, ref int y)
        {
            Rectangle row = new Rectangle(S(Pad), y, S(ContentWidth), S(RowHeight));
            const TextFormatFlags flags = TextFormatFlags.VerticalCenter | TextFormatFlags.NoPadding;
            TextRenderer.DrawText(g, name, Font, row, label, flags);
            TextRenderer.DrawText(g, Percent(percent), Font, row, value, flags | TextFormatFlags.Right);

            Rectangle bar = new Rectangle(row.X + S(36), y + S(RowHeight) / 2 - S(3), S(74), S(6));
            using (Brush b = new SolidBrush(track)) g.FillRectangle(b, bar);
            if (percent != null)
            {
                Color c = percent < 60 ? Color.FromArgb(74, 201, 126) : percent < 85 ? Color.FromArgb(245, 190, 65) : Color.FromArgb(240, 88, 88);
                using (Brush b = new SolidBrush(c)) g.FillRectangle(b, bar.X, bar.Y, (int)Math.Round(bar.Width * percent.Value / 100), bar.Height);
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
