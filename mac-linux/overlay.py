"""屏幕右上角的使用率悬浮窗（macOS / Linux）。始终置顶，不抢焦点，鼠标可以穿透。"""
import glob
import json
import platform
import re
import shutil
import threading
from pathlib import Path

ITEMS = ("cpu", "ram", "gpu")
OPACITIES = list(range(100, 10, -10))
DEFAULTS = {"visible": False, "cpu": True, "ram": True, "gpu": True, "opacity": 80}
WIDTH, ROW, PAD = 166, 20, 8


class Usage:
    """使用率百分比；None 表示暂无数据或本机不支持。CPU 是两次 read 之间的平均值。"""

    def __init__(self, run, system=None, sysfs="/sys"):
        import psutil
        self.psutil, self.run, self.sysfs = psutil, run, sysfs
        self.system = system or platform.system()
        self.nvidia = shutil.which("nvidia-smi")
        psutil.cpu_percent()

    def read(self, items=ITEMS):
        readers = {"cpu": self.psutil.cpu_percent, "gpu": self.gpu,
                   "ram": lambda: self.psutil.virtual_memory().percent}
        return {name: readers[name]() for name in ITEMS if name in items}

    def gpu(self):
        """有多块显卡时取最忙的一块。"""
        try:
            values = self.gpu_mac() if self.system == "Darwin" else self.gpu_linux()
        except Exception:       # 驱动异常时只是不显示这一项
            return None
        return max(values) if values else None

    def gpu_mac(self):
        text = self.run("/usr/sbin/ioreg", "-r", "-d", "1", "-w", "0", "-c", "IOAccelerator")
        return [float(v) for v in re.findall(r'"Device Utilization %"\s*=\s*(\d+)', text)]

    def gpu_linux(self):
        # AMD 由内核直接提供；Intel 没有免管理员权限的读取方式
        values = [float(Path(f).read_text()) for f in glob.glob(self.sysfs + "/class/drm/card*/device/gpu_busy_percent")]
        # 独显休眠时不去查询，以免把它唤醒而耗电
        states = [Path(f).read_text().strip()
                  for f in glob.glob(self.sysfs + "/bus/pci/drivers/nvidia/*/power/runtime_status")]
        if self.nvidia and not (states and all(s == "suspended" for s in states)):
            text = self.run(self.nvidia, "--query-gpu=utilization.gpu", "--format=csv,noheader,nounits")
            values += [float(v) for v in re.findall(r"^\s*(\d+)\s*$", text, re.M)]
        return values


def draw(values, opacity, scale):
    """画出悬浮窗内容；透明度直接写进图片的 alpha 通道。"""
    from PIL import Image, ImageDraw, ImageFont
    size = (WIDTH * scale, (len(values) * ROW + 2 * PAD) * scale)
    img = Image.new("RGB", size, (24, 26, 32))
    d = ImageDraw.Draw(img)
    font = ImageFont.load_default(12 * scale)
    for i, (name, value) in enumerate(values.items()):
        y = (PAD + i * ROW + ROW / 2) * scale
        d.text((PAD * scale, y), name.upper(), (190, 196, 208), font, anchor="lm")
        d.text((size[0] - PAD * scale, y), "--" if value is None else "%.0f%%" % value, "white", font, anchor="rm")
        x, w, h = 44 * scale, 74 * scale, 3 * scale
        d.rectangle((x, y - h, x + w, y + h), (62, 66, 78))
        if value:
            color = (74, 201, 126) if value < 60 else (245, 190, 65) if value < 85 else (240, 88, 88)
            d.rectangle((x, y - h, x + w * min(value, 100) / 100, y + h), color)
    alpha = Image.new("L", size, 0)
    ImageDraw.Draw(alpha).rounded_rectangle((0, 0, size[0] - 1, size[1] - 1), 8 * scale, round(255 * opacity / 100))
    img.putalpha(alpha)
    return img


class MacWindow:
    scale = 2       # 按 Retina 绘制，普通屏幕会自动缩小
    panel = None

    def show(self, img):
        import io
        from PyObjCTools import AppHelper
        data = io.BytesIO()
        img.save(data, "PNG")
        AppHelper.callAfter(self._show, data.getvalue(), img.width / self.scale, img.height / self.scale)

    def hide(self):
        from PyObjCTools import AppHelper
        AppHelper.callAfter(lambda: self.panel and self.panel.orderOut_(None))

    def _show(self, png, width, height):
        import AppKit
        from Foundation import NSData, NSMakeRect
        if self.panel is None:
            p = AppKit.NSPanel.alloc().initWithContentRect_styleMask_backing_defer_(
                NSMakeRect(0, 0, width, height),
                AppKit.NSWindowStyleMaskBorderless | AppKit.NSWindowStyleMaskNonactivatingPanel,
                AppKit.NSBackingStoreBuffered, False)
            p.setLevel_(AppKit.NSStatusWindowLevel)
            p.setOpaque_(False)
            p.setBackgroundColor_(AppKit.NSColor.clearColor())
            p.setHasShadow_(False)
            p.setIgnoresMouseEvents_(True)
            p.setHidesOnDeactivate_(False)
            p.setReleasedWhenClosed_(False)
            p.setCollectionBehavior_(AppKit.NSWindowCollectionBehaviorCanJoinAllSpaces
                                     | AppKit.NSWindowCollectionBehaviorStationary
                                     | AppKit.NSWindowCollectionBehaviorFullScreenAuxiliary)
            p.setContentView_(AppKit.NSImageView.alloc().initWithFrame_(NSMakeRect(0, 0, width, height)))
            self.panel = p
        image = AppKit.NSImage.alloc().initWithData_(NSData.dataWithBytes_length_(png, len(png)))
        image.setSize_((width, height))
        area = AppKit.NSScreen.screens()[0].visibleFrame()     # 已排除菜单栏；原点在左下角
        self.panel.setFrame_display_(NSMakeRect(
            area.origin.x + area.size.width - width - 12,
            area.origin.y + area.size.height - height - 12, width, height), True)
        self.panel.contentView().setImage_(image)
        self.panel.orderFrontRegardless()


class GtkWindow:
    """Wayland 不允许程序自己决定窗口位置，所以通过 X11 / XWayland 显示。"""
    window = pixbuf = None

    def __init__(self):
        from gi.repository import Gdk
        display = Gdk.Display.get_default()
        if display is None or type(display).__gtype__.name != "GdkX11Display":
            raise RuntimeError("no X11 display")
        self.monitor = lambda: display.get_primary_monitor() or display.get_monitor(0)
        self.scale = self.monitor().get_scale_factor()

    @staticmethod
    def prepare():
        """必须在 GTK 初始化（即导入 pystray）之前调用。"""
        try:
            import gi
            gi.require_version("Gdk", "3.0")
            from gi.repository import Gdk
            Gdk.set_allowed_backends("x11,*")
        except (ImportError, ValueError):
            pass

    def show(self, img):
        from gi.repository import GLib
        GLib.idle_add(self._show, img)

    def hide(self):
        from gi.repository import GLib
        GLib.idle_add(lambda: self.window and self.window.hide())

    def _show(self, img):
        import cairo
        from gi.repository import GdkPixbuf, GLib, Gtk
        width, height = img.width // self.scale, img.height // self.scale
        if self.window is None:
            w = self.window = Gtk.Window(type=Gtk.WindowType.POPUP)
            w.set_app_paintable(True)
            w.set_accept_focus(False)
            visual = w.get_screen().get_rgba_visual()
            if visual:
                w.set_visual(visual)
            w.connect("draw", self._draw)
            w.realize()
            w.input_shape_combine_region(cairo.Region())       # 空区域 = 鼠标穿透
        self.pixbuf = GdkPixbuf.Pixbuf.new_from_bytes(
            GLib.Bytes.new(img.tobytes()), GdkPixbuf.Colorspace.RGB, True, 8, img.width, img.height, img.width * 4)
        area = self.monitor().get_workarea()
        self.window.set_size_request(width, height)
        self.window.resize(width, height)
        # 放在标题栏高度以下，不挡住最大化窗口的关闭按钮
        self.window.move(area.x + area.width - width - 12, area.y + 44)
        self.window.show()
        self.window.queue_draw()

    def _draw(self, _widget, cr):
        import cairo
        from gi.repository import Gdk
        cr.set_operator(cairo.OPERATOR_SOURCE)
        cr.scale(1 / self.scale, 1 / self.scale)
        Gdk.cairo_set_source_pixbuf(cr, self.pixbuf, 0, 0)
        cr.paint()
        return True


class Overlay:
    def __init__(self, path, run):
        self.path, self.run = Path(path), run
        self.settings = dict(DEFAULTS)
        try:
            saved = json.loads(self.path.read_text(encoding="utf-8"))
            self.settings.update({k: v for k, v in saved.items() if type(v) is type(DEFAULTS.get(k))})
        except (OSError, ValueError, AttributeError):
            pass
        self.settings["opacity"] = max(20, min(100, self.settings["opacity"]))
        self.window, self.changed = None, threading.Event()

    def items(self):
        return [i for i in ITEMS if self.settings[i]] if self.settings["visible"] else []

    def change(self, key, value):
        previous = self.settings[key]
        self.settings[key] = value
        try:
            self.start()
        except Exception:
            self.settings[key] = previous
            raise
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(self.settings), encoding="utf-8")
        self.changed.set()

    def start(self):
        """需要显示时才创建窗口和采样线程；之后一直复用。"""
        if self.window is None and self.items():
            usage = Usage(self.run)
            self.window = MacWindow() if platform.system() == "Darwin" else GtkWindow()
            threading.Thread(target=self._loop, args=(usage,), daemon=True).start()

    def _loop(self, usage):
        while True:
            items = self.items()
            if items:
                values = usage.read(items)
                self.window.show(draw(values, self.settings["opacity"], self.window.scale))
            else:
                self.window.hide()
            self.changed.wait(1 if items else None)
            self.changed.clear()
