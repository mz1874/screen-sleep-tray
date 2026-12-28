#!/usr/bin/env python3
"""息屏睡眠助手（macOS / Linux GNOME 版）。Windows 请使用 ScreenSleepTray.exe。

发布时由 build.sh 打包成 dmg / deb / 单文件程序，用户不需要 Python。从源码运行：

    python3 screen_sleep.py               托盘常驻（需要 pystray、Pillow 和 psutil）
    python3 screen_sleep.py --mcp         MCP 服务（stdio；只有读取使用率需要 psutil）
    python3 screen_sleep.py --mcp-config  打印 MCP 客户端配置

MCP 的工具名、参数和返回格式与 Windows 版一致。需要 Python 3.8+，以及同目录的 strings.json。
"""
import json
import os
import platform
import plistlib
import re
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

import overlay

VERSION = "1.5.0"
FROZEN = getattr(sys, "frozen", False)      # 是否为打包后的程序
AC, BATTERY = "ac", "battery"
SCREEN, SLEEP = "screen_off_minutes", "sleep_minutes"


STRINGS = json.loads((Path(__file__).resolve().parent / "strings.json").read_text(encoding="utf-8"))
language = "en"     # MCP 面向模型，固定用英文；托盘启动时改为用户的语言


def t(key, *args):
    return STRINGS[language][key].format(*args)


class PowerError(Exception):
    """可以直接展示给用户的错误。"""


def launch_command():
    """重新启动本程序所用的命令。"""
    return [sys.executable] if FROZEN else [sys.executable, os.path.abspath(__file__)]


def child_env():
    """子进程的环境变量。

    PyInstaller 会把 LD_LIBRARY_PATH、GIO_MODULE_DIR 等指向程序包内部；不还原的话，
    系统的 gsettings 会加载错误的库，或者找不到 dconf 而让写入悄悄丢失。
    """
    env = dict(os.environ)
    bundle = getattr(sys, "_MEIPASS", None)
    if bundle:
        for key, value in list(env.items()):
            if key.endswith("_ORIG"):
                continue
            if key + "_ORIG" in env:
                env[key] = env[key + "_ORIG"]
            elif bundle in value:
                kept = [p for p in value.split(os.pathsep) if bundle not in p]
                if kept:
                    env[key] = os.pathsep.join(kept)
                else:
                    del env[key]
    return env


def run(*cmd):
    """运行系统命令并返回标准输出；失败时抛出 PowerError。"""
    env = dict(child_env(), LC_ALL="C")
    try:
        p = subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True,
                           text=True, encoding="utf-8", errors="replace", env=env)
    except OSError as e:
        raise PowerError(t("err_command", cmd[0], e))
    if p.returncode != 0:
        raise PowerError((p.stderr or p.stdout).strip() or t("failed", cmd[0]))
    return p.stdout


# ---------- 各平台后端 ----------
# get(source) -> {SCREEN: 分钟, SLEEP: 分钟}；apply({source: {SCREEN/SLEEP: 分钟}})

class MacBackend:
    """pmset。读取不需要权限，修改时由系统弹出管理员密码框。"""
    note = "Values are minutes; 0 = never. macOS only keeps whole minutes"
    shared_screen = False
    HEADERS = {AC: "AC Power:", BATTERY: "Battery Power:"}

    def get(self, source):
        section, values = None, {}
        for line in run("/usr/bin/pmset", "-g", "custom").splitlines():
            if line and not line[0].isspace():
                section = line.strip()
            elif section == self.HEADERS[source]:
                m = re.match(r"\s+(displaysleep|sleep)\s+(\d+)", line)
                if m:
                    values[SCREEN if m.group(1) == "displaysleep" else SLEEP] = int(m.group(2))
        return {SCREEN: values.get(SCREEN), SLEEP: values.get(SLEEP)}

    def apply(self, changes):
        parts = []
        for source, values in changes.items():
            cmd = "/usr/bin/pmset -c" if source == AC else "/usr/bin/pmset -b"
            for key, name in ((SCREEN, "displaysleep"), (SLEEP, "sleep")):
                if key in values:
                    cmd += " %s %d" % (name, int(values[key] + 0.5))
            parts.append(cmd)
        # 合并成一条命令，只需输入一次密码。命令里只有固定文本和整数，没有注入风险
        script = 'do shell script "%s" with administrator privileges' % " && ".join(parts)
        try:
            run("/usr/bin/osascript", "-e", script)
        except PowerError as e:
            raise PowerError(t("err_cancelled")) if "-128" in str(e) else e

    def has_battery(self):
        return "InternalBattery" in run("/usr/bin/pmset", "-g", "batt")

    def current_source(self):
        return BATTERY if "'Battery Power'" in run("/usr/bin/pmset", "-g", "batt") else AC


class GnomeBackend:
    """gsettings。GNOME 的息屏时间不区分供电方式，睡眠时间区分。"""
    note = "Values are minutes; 0 = never. GNOME has one screen-off timeout shared by ac and battery, so changing one changes both"
    shared_screen = True
    IDLE = ("org.gnome.desktop.session", "idle-delay")
    POWER = "org.gnome.settings-daemon.plugins.power"
    SUPPLIES = Path("/sys/class/power_supply")

    def _sleep_keys(self, source):
        prefix = "sleep-inactive-" + source
        return prefix + "-timeout", prefix + "-type"

    def _seconds(self, schema, key):
        return int(run("gsettings", "get", schema, key).split()[-1])

    def get(self, source):
        timeout, kind = self._sleep_keys(source)
        action = run("gsettings", "get", self.POWER, kind).strip().strip("'")
        sleep = 0 if action == "nothing" else self._seconds(self.POWER, timeout)
        return {SCREEN: round(self._seconds(*self.IDLE) / 60, 2), SLEEP: round(sleep / 60, 2)}

    def apply(self, changes):
        for source, values in changes.items():
            if SCREEN in values:
                run("gsettings", "set", *self.IDLE, str(round(values[SCREEN] * 60)))
            if SLEEP in values:
                timeout, kind = self._sleep_keys(source)
                if values[SLEEP] == 0:
                    run("gsettings", "set", self.POWER, kind, "nothing")
                else:
                    run("gsettings", "set", self.POWER, timeout, str(round(values[SLEEP] * 60)))
                    run("gsettings", "set", self.POWER, kind, "suspend")

    def _supplies(self):
        def read(path):
            try:
                return path.read_text().strip()
            except OSError:
                return ""
        if not self.SUPPLIES.is_dir():
            return []
        # scope=Device 是鼠标、耳机等外设的电池
        return [(read(d / "type"), read(d / "online"), read(d / "status"))
                for d in self.SUPPLIES.iterdir() if read(d / "scope") != "Device"]

    def has_battery(self):
        return any(kind == "Battery" for kind, _, _ in self._supplies())

    def current_source(self):
        supplies = self._supplies()
        if any(kind != "Battery" and online == "1" for kind, online, _ in supplies):
            return AC
        return BATTERY if any(k == "Battery" and s == "Discharging" for k, _, s in supplies) else AC


def detect_backend():
    system = platform.system()
    if system == "Darwin":
        return MacBackend()
    if system == "Linux":
        desktop = os.environ.get("XDG_CURRENT_DESKTOP", "")
        # 变量为空时（例如由后台服务启动）直接尝试 gsettings
        if desktop and not {"GNOME", "Unity"} & set(desktop.split(":")):
            raise PowerError(t("err_desktop", desktop))
        if not shutil.which("gsettings"):
            raise PowerError(t("err_gsettings"))
        return GnomeBackend()
    if system == "Windows":
        raise PowerError(t("err_windows"))
    raise PowerError(t("err_system", system))


# ---------- MCP ----------

PROTOCOLS = ["2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05"]


def _minutes_schema(text):
    return {"type": "number", "minimum": 0, "maximum": 1440,
            "description": text + ". 0 = never, otherwise 1 to 1440."}


TOOLS = [
    {"name": "get_system_usage",
     "description": "Read current CPU, memory and GPU usage of this computer in percent, averaged over about "
                    "half a second. gpu_percent is null when the system does not report it.",
     "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
     "annotations": {"readOnlyHint": True, "openWorldHint": False}},
    {"name": "get_power_timeouts",
     "description": "Read how long this computer idles before the screen turns off and before it sleeps, "
                    "in minutes (0 = never), for plugged in (ac) and on battery (battery).",
     "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
     "annotations": {"readOnlyHint": True, "openWorldHint": False}},
    {"name": "set_power_timeouts",
     "description": "Set this computer's screen-off and/or sleep timeout. Takes effect immediately. "
                    "Give at least one timeout; omitted ones stay unchanged. Returns all settings after "
                    "the change. On macOS the user has to approve a system password prompt.",
     "inputSchema": {"type": "object", "additionalProperties": False, "properties": {
         SCREEN: _minutes_schema("Idle minutes before the screen turns off"),
         SLEEP: _minutes_schema("Idle minutes before the computer sleeps"),
         "power_source": {
             "type": "string", "enum": ["current", AC, BATTERY, "both"], "default": "current",
             "description": "Which power state to change: current = the one in use now (default), "
                            "ac = plugged in, battery = on battery, both"}}},
     "annotations": {"readOnlyHint": False, "destructiveHint": False,
                     "idempotentHint": True, "openWorldHint": False}},
]


class RpcError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def snapshot(backend):
    return {"current_power_source": backend.current_source(), "has_battery": backend.has_battery(),
            AC: backend.get(AC), BATTERY: backend.get(BATTERY), "note": backend.note}


def system_usage():
    usage = overlay.Usage(run)
    time.sleep(0.5)
    values, memory = usage.read(), usage.psutil.virtual_memory()
    return {"cpu_percent": values["cpu"], "ram_percent": values["ram"],
            "ram_used_gb": round((memory.total - memory.available) / 2 ** 30, 1),
            "ram_total_gb": round(memory.total / 2 ** 30, 1), "gpu_percent": values["gpu"]}


def parse_changes(backend, args):
    unknown = set(args) - {SCREEN, SLEEP, "power_source"}
    if unknown:
        raise PowerError("Unknown argument: " + ", ".join(sorted(unknown)))
    values = {}
    for key in (SCREEN, SLEEP):
        v = args.get(key)
        if v is None:
            continue
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            raise PowerError(key + " must be a number")
        if v != 0 and not 1 <= v <= 1440:
            raise PowerError(key + " must be 0 (never) or between 1 and 1440 minutes")
        values[key] = v
    if not values:
        raise PowerError("Give at least one of screen_off_minutes and sleep_minutes")
    source = args.get("power_source")
    if source is None or source == "current":
        targets = [backend.current_source()]
    elif source in (AC, BATTERY):
        targets = [source]
    elif source == "both":
        targets = [AC, BATTERY] if backend.has_battery() else [AC]
    else:
        raise PowerError("power_source must be current, ac, battery or both")
    return {t: values for t in targets}


def call_tool(name, args, get_backend):
    if name not in [tool["name"] for tool in TOOLS]:
        raise RpcError(-32602, "Unknown tool: %s" % name)
    try:
        if name == "get_system_usage":
            result = system_usage()
        else:
            backend = get_backend()
            if name == "set_power_timeouts":
                backend.apply(parse_changes(backend, args))
            result = snapshot(backend)
        text, failed = json.dumps(result, ensure_ascii=False), False
    except Exception as e:
        text, failed = str(e), True
    return {"content": [{"type": "text", "text": text}], "isError": failed}


def dispatch(method, params, get_backend):
    if method == "initialize":
        wanted = params.get("protocolVersion")
        return {"protocolVersion": wanted if wanted in PROTOCOLS else PROTOCOLS[0],
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "screen-sleep-tray", "version": VERSION}}
    if method == "ping":
        return {}
    if method == "tools/list":
        return {"tools": TOOLS}
    if method == "tools/call":
        args = params.get("arguments")
        return call_tool(params.get("name"), args if isinstance(args, dict) else {}, get_backend)
    raise RpcError(-32601, "Method not found: %s" % method)


def handle(line, get_backend=detect_backend):
    """处理一行 JSON-RPC，返回响应对象；通知返回 None。"""
    def error(id_, code, message):
        return {"jsonrpc": "2.0", "id": id_, "error": {"code": code, "message": message}}
    try:
        msg = json.loads(line)
    except ValueError:
        return error(None, -32700, "Parse error")
    if not isinstance(msg, dict):
        return error(None, -32600, "Invalid Request")
    if "id" not in msg:
        return None
    if not isinstance(msg.get("method"), str):
        return error(msg["id"], -32600, "Invalid Request")
    params = msg.get("params")
    try:
        result = dispatch(msg["method"], params if isinstance(params, dict) else {}, get_backend)
        return {"jsonrpc": "2.0", "id": msg["id"], "result": result}
    except RpcError as e:
        return error(msg["id"], e.code, str(e))


def serve_mcp():
    sys.stdin.reconfigure(encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8", newline="\n")
    for line in sys.stdin:
        if line.strip():
            reply = handle(line)
            if reply is not None:
                print(json.dumps(reply, ensure_ascii=False), flush=True)


def mcp_config():
    return json.dumps({"mcpServers": {"screen-sleep": {
        "command": launch_command()[0], "args": launch_command()[1:] + ["--mcp"]}}},
        ensure_ascii=False, indent=2)


# ---------- 界面语言 ----------

def config_dir():
    if platform.system() == "Darwin":
        return Path.home() / "Library/Application Support/screen-sleep-tray"
    base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base) / "screen-sleep-tray"


def match_language(name):
    """zh-Hant-TW、zh_CN.UTF-8、ja_JP 等 -> strings.json 中的代码；没有对应翻译时返回 None。"""
    n = re.split(r"[.@]", name)[0].replace("_", "-").lower()
    parts = n.split("-")
    if parts[0] == "zh":
        return "zh-TW" if {"hant", "tw", "hk", "mo"} & set(parts) else "zh-CN"
    return parts[0] if parts[0] in STRINGS else None


def system_language():
    if platform.system() == "Darwin":
        try:
            names = re.findall(r"[\w-]+", run("/usr/bin/defaults", "read", "-g", "AppleLanguages"))
        except PowerError:
            names = []
    else:
        env = os.environ.get
        names = (env("LANGUAGE") or "").split(":") + [
            env("LC_ALL") or env("LC_MESSAGES") or env("LANG") or ""]
    return next((m for m in map(match_language, names) if m), "en")


def language_choice():
    """用户手动选择的语言；None 表示跟随系统。"""
    try:
        code = (config_dir() / "language").read_text(encoding="utf-8").strip()
    except OSError:
        return None
    return code if code in STRINGS else None


def set_language(code):
    global language
    path = config_dir() / "language"
    if code:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(code, encoding="utf-8")
    elif path.exists():
        path.unlink()
    language = code or system_language()


# ---------- 开机自启 ----------

def autostart_file():
    if platform.system() == "Darwin":
        return Path.home() / "Library/LaunchAgents/local.screen-sleep-tray.plist"
    base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base) / "autostart/screen-sleep-tray.desktop"


def autostart_content():
    command = launch_command()
    if platform.system() == "Darwin":
        return plistlib.dumps({"Label": "local.screen-sleep-tray", "ProgramArguments": command,
                               "RunAtLoad": True, "LimitLoadToSessionType": "Aqua"})

    def quote(s):   # desktop entry 规范：先按 Exec 规则转义，再按字符串规则转义反斜杠
        s = re.sub(r'(["`$\\])', r"\\\1", s).replace("%", "%%")
        return '"' + s.replace("\\", "\\\\") + '"'
    return ("[Desktop Entry]\nType=Application\nName=%s\nExec=%s\n"
            % (t("app_name"), " ".join(map(quote, command)))).encode("utf-8")


def toggle_autostart():
    path = autostart_file()
    if path.exists():
        path.unlink()
    else:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(autostart_content())


# ---------- 托盘 ----------

PRESETS = [1, 2, 3, 5, 10, 15, 20, 30, 45, 60, 120, 180, 0]


def format_minutes(m):
    if m is None:
        return t("unknown")
    if m == 0:
        return t("never")
    if m % 60 == 0:
        return t("hour" if m == 60 else "hours", "%d" % (m // 60))
    return t("minutes", "%g" % m)


def show_error(message):
    """双击启动时看不到终端，所以同时弹出对话框。"""
    print("screen-sleep-tray: " + message, file=sys.stderr, flush=True)
    title = t("app_name")
    if platform.system() == "Darwin":
        commands = [["/usr/bin/osascript", "-e", "on run argv", "-e",
                     "display alert (item 1 of argv) message (item 2 of argv)", "-e", "end run", title, message]]
    else:
        commands = [["zenity", "--error", "--no-markup", "--title", title, "--text", message],
                    ["kdialog", "--title", title, "--error", message],
                    ["notify-send", title, message]]
    for cmd in commands:
        if shutil.which(cmd[0]):
            subprocess.run(cmd, env=child_env(), stdin=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return


def single_instance():
    """返回需要一直持有的锁文件；已有实例在运行时返回 None。"""
    import fcntl
    config_dir().mkdir(parents=True, exist_ok=True)
    lock = open(config_dir() / "lock", "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        lock.close()
        return None
    return lock


def share_mcp_config():
    """macOS 直接复制到剪贴板；Linux 各桌面的剪贴板工具不统一，改为用文本编辑器打开。"""
    if platform.system() == "Darwin":
        subprocess.run(["/usr/bin/pbcopy"], input=mcp_config().encode("utf-8"), check=True,
                       env=dict(child_env(), LC_CTYPE="UTF-8"))
    else:
        path = config_dir() / "mcp-config.txt"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(mcp_config(), encoding="utf-8")
        run("xdg-open", str(path))


def make_image():
    from PIL import Image, ImageDraw
    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    blue = (47, 111, 235, 255)
    d.rectangle((26, 48, 37, 56), fill=blue)
    d.rectangle((16, 54, 47, 59), fill=blue)
    d.rounded_rectangle((2, 4, 61, 49), 6, fill=blue)
    d.ellipse((18, 12, 45, 39), fill=(255, 214, 92, 255))
    d.ellipse((28, 8, 51, 31), fill=blue)
    return img


def on_main_thread(action):
    """AppKit 只能在主线程操作；其他平台直接执行。"""
    if platform.system() == "Darwin" and threading.current_thread() is not threading.main_thread():
        from PyObjCTools import AppHelper
        AppHelper.callAfter(action)
    else:
        action()


class Tray:
    def __init__(self, backend):
        if platform.system() == "Linux":
            overlay.GtkWindow.prepare()
        import pystray
        self.ps, self.backend = pystray, backend
        self.overlay = overlay.Overlay(config_dir() / "overlay.json", run)
        self.battery = backend.has_battery()
        self.state = self.read()
        self.icon = pystray.Icon("screen-sleep-tray", make_image(), self.title(), self.menu())
        if not self.icon.HAS_MENU:
            raise PowerError(t("err_menu"))

    def read(self):
        return {"source": self.backend.current_source(), AC: self.backend.get(AC),
                BATTERY: self.backend.get(BATTERY) if self.battery else None}

    def title(self):
        source = self.state["source"] if self.battery else AC
        now = self.state[source]
        return t("tip", format_minutes(now[SCREEN]), format_minutes(now[SLEEP]), t(source))

    def menu(self):
        Menu, Item = self.ps.Menu, self.ps.MenuItem
        items = []
        for source in (AC, BATTERY):
            if source == BATTERY and not self.battery:
                continue
            if self.backend.shared_screen:
                if source == AC:
                    items.append(self.submenu(AC, SCREEN, shared=True))
            else:
                items.append(self.submenu(source, SCREEN))
            items.append(self.submenu(source, SLEEP))
        return Menu(*items, Menu.SEPARATOR,
                    Item(t("autostart"), lambda icon, item: self.guard(toggle_autostart),
                         checked=lambda item: autostart_file().exists()),
                    Item(t("copy_mcp" if platform.system() == "Darwin" else "show_mcp"),
                         lambda icon, item: threading.Thread(
                             target=self.guard, args=(share_mcp_config,), daemon=True).start()),
                    Item(t("overlay"), self.overlay_menu()),
                    Item(t("language"), Menu(self.language_item(None), *map(self.language_item, STRINGS))),
                    Item(t("exit"), lambda icon, item: icon.stop()))

    def overlay_menu(self):
        Menu, Item, settings = self.ps.Menu, self.ps.MenuItem, self.overlay.settings

        def toggle(key, text):
            return Item(text, lambda icon, item: self.change_overlay(**{key: not settings[key]}),
                        checked=lambda item: settings[key])

        def metric(key):
            # 悬浮窗没打开时点某一项，表示想看这一项：打开悬浮窗，而不是悄悄把它关掉
            return Item(t(key), lambda icon, item: self.change_overlay(
                **{key: not (settings["visible"] and settings[key]), "visible": True}),
                        checked=lambda item: settings[key])

        def background(name, color):
            return Item(t(name), lambda icon, item: self.change_overlay(background=color),
                        checked=lambda item: settings["background"] == color, radio=True)

        def custom(icon, item):
            def choose():
                overlay.choose_color(settings["background"], run,
                                     lambda color: self.change_overlay(background=color))
            threading.Thread(target=self.guard, args=(choose,), daemon=True).start()

        def opacity(percent):
            return Item("%d%%" % percent, lambda icon, item: self.change_overlay(opacity=percent),
                        checked=lambda item: settings["opacity"] == percent, radio=True)
        return Menu(toggle("visible", t("overlay_show")), Menu.SEPARATOR,
                    *map(metric, overlay.ITEMS), Menu.SEPARATOR,
                    Item(lambda item: t("menu_item_shared", t("opacity"), "%d%%" % settings["opacity"]),
                         Menu(*map(opacity, overlay.OPACITIES))),
                    Item(t("background"), Menu(
                        *[background(*b) for b in overlay.BACKGROUNDS.items()],
                        Item(t("bg_custom"), custom, radio=True,
                             checked=lambda item: settings["background"] not in overlay.BACKGROUNDS.values()))),
                    Menu.SEPARATOR, toggle("movable", t("move")),
                    Item(t("reset_pos"), lambda icon, item: self.change_overlay(position=[])))

    def change_overlay(self, **values):
        def action():
            try:
                self.overlay.change(**values)
            except RuntimeError:
                raise PowerError(t("err_overlay"))
        self.guard(action)
        on_main_thread(self.icon.update_menu)

    def language_item(self, code):
        def choose(icon, item):
            def action():
                set_language(code)
                self.icon.title = self.title()
                self.icon.menu = self.menu()
            self.guard(action)
        return self.ps.MenuItem(STRINGS[code]["_name"] if code else t("auto"), choose,
                                checked=lambda item: language_choice() == code, radio=True)

    def submenu(self, source, key, shared=False):
        def preset(minutes):
            return self.ps.MenuItem(
                format_minutes(minutes),
                # 放到后台线程：macOS 等待输入密码时菜单栏不会卡住
                lambda icon, item: threading.Thread(
                    target=self.guard, daemon=True,
                    args=(lambda: self.backend.apply({source: {key: minutes}}),)).start(),
                checked=lambda item: self.state[source][key] == minutes, radio=True)
        name = t("screen_off" if key == SCREEN else "sleep")

        def text(value):
            return t("menu_item_shared", name, value) if shared else t("menu_item", t(source), name, value)
        return self.ps.MenuItem(
            lambda item: text(format_minutes(self.state[source][key])),
            self.ps.Menu(*[preset(m) for m in PRESETS]))

    def guard(self, action):
        try:
            action()
            self.refresh()
        except Exception as e:
            print(e, file=sys.stderr)
            if self.icon.HAS_NOTIFICATION:
                self.icon.notify(str(e), t("app_name"))

    def refresh(self):
        state = self.read()
        if state == self.state:
            return
        self.state = state

        def update():
            self.icon.title = self.title()
            self.icon.update_menu()
        on_main_thread(update)

    def watch(self, icon):
        icon.visible = True
        try:
            self.overlay.start()
        except Exception as e:
            print("overlay: %s" % e, file=sys.stderr)
        while True:                            # 设置可能被 MCP 或系统设置改动
            time.sleep(10)
            try:
                self.refresh()
            except Exception as e:
                print(e, file=sys.stderr)

    def run(self):
        # setup 线程不是守护线程，所以在里面再起一个，保证“退出”后进程能结束
        self.icon.run(setup=lambda icon: threading.Thread(
            target=self.watch, args=(icon,), daemon=True).start())


def main(argv):
    global language
    if argv == ["--mcp"]:
        serve_mcp()
        return 0
    if argv == ["--mcp-config"]:
        print(mcp_config())
        return 0
    if argv:
        print(__doc__)
        return 0 if argv[0] in ("-h", "--help") else 2
    language = language_choice() or system_language()
    try:
        lock = single_instance()
        if lock is None:
            show_error(t("already_running"))
            return 1
        Tray(detect_backend()).run()
    except ImportError as e:
        show_error(t("err_import", e))
        return 1
    except Exception as e:
        show_error(t("failed", e))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
