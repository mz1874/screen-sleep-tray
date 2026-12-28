"""在真实系统上冒烟测试（会短暂修改再恢复电源设置，供 CI 使用）。

    python tests/smoke.py mcp  <启动命令...>   通过 MCP 读取、修改、核对、恢复
    python tests/smoke.py overlay <启动命令...>  打开悬浮窗，截屏确认右上角确实出现了（需要 Pillow）
    python tests/smoke.py tray <启动命令...>   启动托盘，确认 10 秒后仍在运行且没有报错
"""
import base64
import io
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path


def call(cmd, name, **args):
    msg = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": args}}
    p = subprocess.run(cmd + ["--mcp"], input=json.dumps(msg) + "\n", capture_output=True,
                       encoding="utf-8", timeout=60)
    print(p.stdout, p.stderr)
    result = json.loads(p.stdout)["result"]
    assert not result["isError"], result
    return json.loads(result["content"][0]["text"])


def mcp(cmd):
    before = call(cmd, "get_power_timeouts")["ac"]
    wanted = {"screen_off_minutes": 17, "sleep_minutes": 43}
    call(cmd, "set_power_timeouts", power_source="ac", **wanted)
    assert call(cmd, "get_power_timeouts")["ac"] == wanted
    call(cmd, "set_power_timeouts", power_source="ac", **before)
    assert call(cmd, "get_power_timeouts")["ac"] == before
    usage = call(cmd, "get_system_usage")
    assert 0 <= usage["cpu_percent"] <= 100 and 0 < usage["ram_percent"] < 100 and usage["ram_total_gb"] > 1


def uses_appindicator(group):
    for pid in filter(str.isdigit, os.listdir("/proc")):
        try:
            if os.getpgid(int(pid)) == group and "appindicator" in open("/proc/%s/maps" % pid).read():
                return True
        except OSError:
            pass
    return False


def enable_overlay():
    """直接写入设置，等同于用户在菜单里打开悬浮窗；只用于一次性的 CI 环境。"""
    if os.name == "nt":
        import winreg
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, r"Software\ScreenSleepTray") as key:
            winreg.SetValueEx(key, "Overlay", 0, winreg.REG_DWORD, 1)
            winreg.SetValueEx(key, "OverlayOpacity", 0, winreg.REG_DWORD, 100)
        return
    home = Path.home()
    base = home / "Library/Application Support" if sys.platform == "darwin" else \
        Path(os.environ.get("XDG_CONFIG_HOME") or home / ".config")
    path = base / "screen-sleep-tray/overlay.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('{"visible": true, "opacity": 100}', encoding="utf-8")


def corner():
    """屏幕右上角的截图，以及其中接近悬浮窗背景色的像素数。"""
    from PIL import ImageGrab
    # Windows 默认不截取带透明度的窗口
    img = ImageGrab.grab(include_layered_windows=True).convert("RGB")
    img = img.crop((max(0, img.width - 260), 0, img.width, 200))
    data = img.tobytes()
    near = sum(all(abs(a - b) <= 6 for a, b in zip(data[i:i + 3], (24, 26, 32))) for i in range(0, len(data), 3))
    return img, near


def check_window(pid):
    """Windows：直接向系统查询悬浮窗的状态，不受其他窗口遮挡影响。"""
    import ctypes
    from ctypes import wintypes
    user32 = ctypes.windll.user32
    user32.SetProcessDPIAware()
    user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.GetLayeredWindowAttributes.argtypes = [wintypes.HWND] + [ctypes.c_void_p] * 3
    found = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def visit(hwnd, _):
        owner = wintypes.DWORD()
        user32.GetWindowThreadProcessId(wintypes.HWND(hwnd), ctypes.byref(owner))
        if owner.value == pid and user32.IsWindowVisible(wintypes.HWND(hwnd)):
            rect, alpha = wintypes.RECT(), ctypes.c_ubyte()
            user32.GetWindowRect(wintypes.HWND(hwnd), ctypes.byref(rect))
            ok = user32.GetLayeredWindowAttributes(hwnd, None, ctypes.byref(alpha), None)
            style = user32.GetWindowLongW(hwnd, -20)
            found.append((bool(ok), alpha.value, bool(style & 0x8), bool(style & 0x20),
                          user32.GetSystemMetrics(0) - rect.right, rect.top))
        return True

    user32.EnumWindows(visit, 0)
    print("windows (layered, alpha, topmost, click-through, from right, from top):", found)
    assert len(found) == 1, "expected exactly one visible window"
    layered, alpha, topmost, through, right, top = found[0]
    assert layered and alpha == 255 and topmost and through and 0 <= right < 60 and 0 < top < 150


def overlay(cmd):
    _, before = corner()
    enable_overlay()
    p = subprocess.Popen(cmd, stderr=subprocess.PIPE, start_new_session=os.name == "posix")
    start = time.monotonic()
    while True:         # CI 机器有时很慢，最多等 40 秒
        time.sleep(2)
        img, after = corner()
        elapsed = time.monotonic() - start
        if after - before > 5000 or elapsed > 40 or p.poll() is not None:
            break
    print("waited %.0f s, exit code %s" % (elapsed, p.poll()))
    try:
        if os.name == "nt":
            check_window(p.pid)
    finally:
        os.killpg(p.pid, signal.SIGKILL) if os.name == "posix" else p.kill()
    print(p.communicate()[1].decode(errors="replace"))
    data = io.BytesIO()
    img.save(data, "PNG")
    print("PNG:" + base64.b64encode(data.getvalue()).decode() + ":END")
    print("background pixels: %d -> %d" % (before, after))
    if os.environ.get("SCREEN_COVERED"):
        print("pixel check skipped: the screen is covered on this machine")
    else:
        assert after - before > 5000, "overlay not visible"


def tray(cmd):
    posix = os.name == "posix"
    p = subprocess.Popen(cmd, stderr=subprocess.PIPE, start_new_session=posix)
    try:
        _, err = p.communicate(timeout=10)
        sys.exit("tray exited early (%s): %s" % (p.returncode, err.decode(errors="replace")))
    except subprocess.TimeoutExpired:
        # GNOME 只显示 AppIndicator 图标，确认程序没有退回到别的方式
        indicator = not sys.platform.startswith("linux") or uses_appindicator(p.pid)
        os.killpg(p.pid, signal.SIGKILL) if posix else p.kill()
        err = p.communicate()[1].decode(errors="replace")
        print(err)
        # 程序自己的错误以 "screen-sleep-tray: " 开头；GTK 日志是 "(screen-sleep-tray:PID)"
        assert "Traceback" not in err
        assert not any(line.startswith("screen-sleep-tray: ") for line in err.splitlines())
        assert indicator, "AppIndicator is not in use"


{"mcp": mcp, "tray": tray, "overlay": overlay}[sys.argv[1]](sys.argv[2:])
print("OK")
