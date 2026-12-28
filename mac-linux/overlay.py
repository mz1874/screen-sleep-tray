"""使用率悬浮窗（macOS / Linux），默认在屏幕右上角。始终置顶，不抢焦点；未开启拖动时鼠标可以穿透。"""
import functools
import glob
import json
import platform
import re
import shutil
import threading
import time
from pathlib import Path

ITEMS = ("cpu", "ram", "gpu")
OPACITIES = list(range(100, 10, -10))
BACKGROUNDS = {"bg_dark": "#181A20", "bg_black": "#000000", "bg_white": "#F5F6F8",
               "bg_blue": "#12305C", "bg_green": "#123D2E", "bg_purple": "#35204F"}
# position 是左上角坐标 [x, y]（y 向下），空列表表示默认位置
DEFAULTS = {"visible": False, "cpu": True, "ram": True, "gpu": True, "opacity": 80,
            "background": BACKGROUNDS["bg_dark"], "movable": False, "position": []}
GPU_SECONDS = 3         # 读取显卡需要启动外部命令，不必每秒一次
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


def clean(saved):
    """丢弃设置文件中无效的内容。"""
    settings = dict(DEFAULTS)
    if isinstance(saved, dict):
        settings.update({k: v for k, v in saved.items() if type(v) is type(DEFAULTS.get(k))})
    settings["opacity"] = max(20, min(100, settings["opacity"]))
    if not re.fullmatch("#[0-9A-Fa-f]{6}", settings["background"]):
        settings["background"] = DEFAULTS["background"]
    position = settings["position"]
    if len(position) != 2 or any(type(v) is not int for v in position):
        settings["position"] = []
    return settings


def fit(position, size, areas):
    """把窗口移进最近的屏幕内（显示器被拔掉或分辨率变小时）。areas 为 (x, y, 宽, 高)。"""
    def inside(area):
        return [max(a, min(p, a + length - s)) for p, s, a, length in zip(position, size, area[:2], area[2:])]
    return min(map(inside, areas), key=lambda q: sum((a - b) ** 2 for a, b in zip(q, position)))


@functools.lru_cache(1)
def load_font(size):
    from PIL import ImageFont
    return ImageFont.load_default(size)


def draw(values, opacity, scale, background=DEFAULTS["background"]):
    """画出悬浮窗内容；透明度直接写进图片的 alpha 通道。"""
    from PIL import Image, ImageDraw
    size = (WIDTH * scale, (len(values) * ROW + 2 * PAD) * scale)
    back = tuple(bytes.fromhex(background[1:]))
    front = 255 if 0.299 * back[0] + 0.587 * back[1] + 0.114 * back[2] < 140 else 0

    def blend(amount):
        return tuple(int(c + (front - c) * amount) for c in back)
    img = Image.new("RGB", size, back)
    d = ImageDraw.Draw(img)
    font = load_font(12 * scale)
    for i, (name, value) in enumerate(values.items()):
        y = (PAD + i * ROW + ROW / 2) * scale
        d.text((PAD * scale, y), name.upper(), blend(0.72), font, anchor="lm")
        d.text((size[0] - PAD * scale, y), "--" if value is None else "%.0f%%" % value, blend(1), font, anchor="rm")
        x, w, h = 44 * scale, 74 * scale, 3 * scale
        d.rectangle((x, y - h, x + w, y + h), blend(0.17))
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
    grab = None     # 拖动时鼠标相对窗口原点的位置

    def __init__(self, moved):
        self.moved = moved

    def show(self, img, position, movable):
        import io
        from PyObjCTools import AppHelper
        data = io.BytesIO()
        img.save(data, "PNG")
        AppHelper.callAfter(self._show, data.getvalue(), img.width / self.scale, img.height / self.scale,
                            position, movable)

    def hide(self):
        from PyObjCTools import AppHelper
        AppHelper.callAfter(lambda: self.panel and self.panel.orderOut_(None))

    def _view(self, frame):
        import AppKit
        window = self

        class OverlayView(AppKit.NSImageView):
            def acceptsFirstMouse_(self, event):
                return True

            def mouseDown_(self, event):
                mouse, origin = AppKit.NSEvent.mouseLocation(), self.window().frame().origin
                window.grab = (mouse.x - origin.x, mouse.y - origin.y)

            def mouseDragged_(self, event):
                if window.grab:
                    mouse = AppKit.NSEvent.mouseLocation()
                    self.window().setFrameOrigin_((mouse.x - window.grab[0], mouse.y - window.grab[1]))

            def mouseUp_(self, event):
                if window.grab:
                    window.grab = None
                    window.moved(window._position())
        return OverlayView.alloc().initWithFrame_(frame)

    @staticmethod
    def _top():
        """主屏幕高度。AppKit 的原点在主屏幕左下角，设置里保存的是从左上角算起的坐标。"""
        import AppKit
        return AppKit.NSScreen.screens()[0].frame().size.height

    def _position(self):
        f = self.panel.frame()
        return [round(f.origin.x), round(self._top() - f.origin.y - f.size.height)]

    def _show(self, png, width, height, position, movable):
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
            p.setHidesOnDeactivate_(False)
            p.setReleasedWhenClosed_(False)
            p.setCollectionBehavior_(AppKit.NSWindowCollectionBehaviorCanJoinAllSpaces
                                     | AppKit.NSWindowCollectionBehaviorStationary
                                     | AppKit.NSWindowCollectionBehaviorFullScreenAuxiliary)
            p.setContentView_(self._view(NSMakeRect(0, 0, width, height)))
            self.panel = p
        image = AppKit.NSImage.alloc().initWithData_(NSData.dataWithBytes_length_(png, len(png)))
        image.setSize_((width, height))
        self.panel.setIgnoresMouseEvents_(not movable)
        if not movable:
            self.grab = None
        if self.grab is None:
            top = self._top()
            areas = [(a.origin.x, top - a.origin.y - a.size.height, a.size.width, a.size.height)
                     for a in (s.visibleFrame() for s in AppKit.NSScreen.screens())]      # 已排除菜单栏
            x, y, w, _ = areas[0]
            x, y = fit(position or (x + w - width - 12, y + 12), (width, height), areas)
            self.panel.setFrame_display_(NSMakeRect(x, top - y - height, width, height), True)
        self.panel.contentView().setImage_(image)
        self.panel.orderFrontRegardless()


class GtkWindow:
    """Wayland 不允许程序自己决定窗口位置，所以通过 X11 / XWayland 显示。"""
    window = pixbuf = grab = None

    def __init__(self, moved):
        from gi.repository import Gdk
        self.moved, self.display = moved, Gdk.Display.get_default()
        display = self.display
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

    def show(self, img, position, movable):
        from gi.repository import GLib
        GLib.idle_add(self._show, img, position, movable)

    def hide(self):
        from gi.repository import GLib
        GLib.idle_add(lambda: self.window and self.window.hide())

    def _press(self, window, event):
        if event.button == 1:
            x, y = window.get_position()
            self.grab = (event.x_root - x, event.y_root - y)

    def _motion(self, window, event):
        if self.grab:
            window.move(int(event.x_root - self.grab[0]), int(event.y_root - self.grab[1]))

    def _release(self, window, event):
        if self.grab and event.button == 1:
            position = [int(event.x_root - self.grab[0]), int(event.y_root - self.grab[1])]
            self.grab = None
            self.moved(position)

    def _show(self, img, position, movable):
        import cairo
        from gi.repository import Gdk, GdkPixbuf, GLib, Gtk
        width, height = img.width // self.scale, img.height // self.scale
        if self.window is None:
            w = self.window = Gtk.Window(type=Gtk.WindowType.POPUP)
            w.set_app_paintable(True)
            w.set_accept_focus(False)
            visual = w.get_screen().get_rgba_visual()
            if visual:
                w.set_visual(visual)
            w.connect("draw", self._draw)
            w.add_events(Gdk.EventMask.BUTTON_PRESS_MASK | Gdk.EventMask.BUTTON_RELEASE_MASK
                         | Gdk.EventMask.BUTTON1_MOTION_MASK)
            w.connect("button-press-event", self._press)
            w.connect("motion-notify-event", self._motion)
            w.connect("button-release-event", self._release)
            w.realize()
            w.get_window().set_cursor(Gdk.Cursor.new_from_name(self.display, "move"))
        self.window.input_shape_combine_region(None if movable else cairo.Region())       # 空区域 = 鼠标穿透
        if not movable:
            self.grab = None
        self.pixbuf = GdkPixbuf.Pixbuf.new_from_bytes(
            GLib.Bytes.new(img.tobytes()), GdkPixbuf.Colorspace.RGB, True, 8, img.width, img.height, img.width * 4)
        self.window.set_size_request(width, height)
        self.window.resize(width, height)
        if self.grab is None:
            area = self.monitor().get_workarea()
            monitors = [self.display.get_monitor(i).get_workarea() for i in range(self.display.get_n_monitors())]
            # 默认放在标题栏高度以下，不挡住最大化窗口的关闭按钮
            self.window.move(*fit(position or (area.x + area.width - width - 12, area.y + 44), (width, height),
                                  [(a.x, a.y, a.width, a.height) for a in monitors]))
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


def choose_color(current, run, done):
    """弹出系统的取色窗口；选好后用 "#RRGGBB" 调用 done，取消则什么也不做。"""
    if platform.system() == "Darwin":
        default = ", ".join(str(c * 257) for c in bytes.fromhex(current[1:]))
        try:
            text = run("/usr/bin/osascript", "-e", "activate", "-e", "choose color default color {%s}" % default)
        except Exception as e:
            if "-128" in str(e):        # 用户取消
                return
            raise
        done("#%02X%02X%02X" % tuple(int(v) // 257 for v in re.findall(r"\d+", text)[:3]))
        return
    from gi.repository import Gdk, GLib, Gtk

    def show():
        dialog = Gtk.ColorChooserDialog()
        color = Gdk.RGBA()
        color.parse(current)
        dialog.set_use_alpha(False)
        dialog.set_rgba(color)

        def respond(_dialog, response):
            c = dialog.get_rgba()
            dialog.destroy()
            if response == Gtk.ResponseType.OK:
                done("#%02X%02X%02X" % tuple(round(v * 255) for v in (c.red, c.green, c.blue)))
        dialog.connect("response", respond)
        dialog.present()
    GLib.idle_add(show)


class Overlay:
    def __init__(self, path, run):
        self.path, self.run = Path(path), run
        try:
            saved = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            saved = None
        self.settings = clean(saved)
        self.window, self.changed, self.woken = None, threading.Event(), False

    def items(self):
        return [i for i in ITEMS if self.settings[i]] if self.settings["visible"] else []

    def change(self, **values):
        previous = dict(self.settings)
        self.settings.update(values)
        try:
            self.start()
        except Exception:
            self.settings.update(previous)
            raise
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(self.settings), encoding="utf-8")
        self.changed.set()

    def start(self):
        """需要显示时才创建窗口和采样线程；之后一直复用。"""
        if self.window is None and self.items():
            usage = Usage(self.run)
            self.window = (MacWindow if platform.system() == "Darwin" else GtkWindow)(
                lambda position: self.change(position=position))
            threading.Thread(target=self._loop, args=(usage,), daemon=True).start()

    def _loop(self, usage):
        shown, values, gpu, gpu_time = None, {}, None, None
        while True:
            now = dict(self.settings)
            items = self.items()
            if items:
                # 刚采样过就被设置改动唤醒时沿用旧值，否则间隔太短，CPU 数值会乱跳
                fresh = usage.read([i for i in items if i != "gpu" and (i not in values or not self.woken)])
                if "gpu" in items and (gpu_time is None or time.monotonic() - gpu_time >= GPU_SECONDS - 0.5):
                    gpu, gpu_time = usage.gpu(), time.monotonic()
                values.update(fresh, gpu=gpu)
                # 画面没有变化时不重画
                current = ({i: None if values[i] is None else round(values[i]) for i in items}, now)
                if current != shown:
                    self.window.show(draw(current[0], now["opacity"], self.window.scale, now["background"]),
                                     now["position"], now["movable"])
                    shown = current
            else:
                self.window.hide()
                shown = None
            self.woken = self.changed.wait(1 if items else None)
            self.changed.clear()
