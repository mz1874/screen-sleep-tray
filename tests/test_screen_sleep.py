"""用模拟的系统命令测试，任何系统上都能运行：python3 -m unittest discover tests"""
import importlib.util
import json
import os
import plistlib
import re
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "mac-linux"))
import overlay  # noqa: E402
import screen_sleep as s  # noqa: E402

PMSET = """Battery Power:
 Sleep On Power Button 1
 powernap             0
 displaysleep         2
 disksleep            10
 sleep                1
AC Power:
 womp                 1
 displaysleep         10
 ttyskeepawake        1
 sleep                0 (sleep prevented by powerd)
"""


def call(backend, name, **args):
    r = s.handle(json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                             "params": {"name": name, "arguments": args}}), lambda: backend)["result"]
    text = r["content"][0]["text"]
    return text if r["isError"] else json.loads(text)


class Mac(unittest.TestCase):
    def setUp(self):
        self.scripts, self.fail, self.batt = [], None, "Now drawing from 'Battery Power'\n -InternalBattery-0"

        def run(*cmd):
            if cmd[0].endswith("osascript"):
                if self.fail:
                    raise s.PowerError(self.fail)
                self.scripts.append(cmd[2])
                return ""
            return PMSET if cmd[-1] == "custom" else self.batt
        p = mock.patch.object(s, "run", run)
        p.start()
        self.addCleanup(p.stop)
        self.b = s.MacBackend()

    def test_read(self):
        r = call(self.b, "get_power_timeouts")
        self.assertEqual(r["ac"], {s.SCREEN: 10, s.SLEEP: 0})
        self.assertEqual(r["battery"], {s.SCREEN: 2, s.SLEEP: 1})
        self.assertEqual(r["current_power_source"], "battery")

    def test_write_both_is_one_prompt(self):
        call(self.b, "set_power_timeouts", screen_off_minutes=5, sleep_minutes=30, power_source="both")
        self.assertEqual(self.scripts, [
            'do shell script "/usr/bin/pmset -c displaysleep 5 sleep 30 && '
            '/usr/bin/pmset -b displaysleep 5 sleep 30" with administrator privileges'])

    def test_desktop_mac_has_no_battery(self):
        self.batt = "Now drawing from 'AC Power'\n"
        call(self.b, "set_power_timeouts", sleep_minutes=0, power_source="both")
        self.assertEqual(self.scripts, ['do shell script "/usr/bin/pmset -c sleep 0" with administrator privileges'])

    def test_cancel(self):
        self.fail = "execution error: User canceled. (-128)"
        self.assertIn("cancelled", call(self.b, "set_power_timeouts", sleep_minutes=5))


class Gnome(unittest.TestCase):
    def setUp(self):
        self.db = {"idle-delay": "300", "sleep-inactive-ac-timeout": "3600", "sleep-inactive-ac-type": "nothing",
                   "sleep-inactive-battery-timeout": "900", "sleep-inactive-battery-type": "suspend"}

        def run(*cmd):
            if cmd[1] == "set":
                self.db[cmd[3]] = cmd[4]
                return ""
            v = self.db[cmd[3]]
            return "uint32 %s\n" % v if cmd[3] == "idle-delay" else v + "\n" if v.isdigit() else "'%s'\n" % v
        p = mock.patch.object(s, "run", run)
        p.start()
        self.addCleanup(p.stop)
        self.b = s.GnomeBackend()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.b.SUPPLIES = Path(tmp.name)

    def supply(self, name, **files):
        d = self.b.SUPPLIES / name
        d.mkdir(exist_ok=True)
        for k, v in files.items():
            (d / k).write_text(v + "\n")

    def test_read_and_write(self):
        self.supply("BAT0", type="Battery", status="Discharging")
        r = call(self.b, "get_power_timeouts")
        self.assertEqual((r["ac"][s.SLEEP], r["battery"][s.SLEEP], r["ac"][s.SCREEN]), (0, 15, 5))
        r = call(self.b, "set_power_timeouts", screen_off_minutes=1.5, sleep_minutes=20, power_source="ac")
        self.assertEqual(r["ac"], {s.SCREEN: 1.5, s.SLEEP: 20})
        self.assertEqual(self.db["sleep-inactive-ac-type"], "suspend")
        r = call(self.b, "set_power_timeouts", sleep_minutes=0)
        self.assertEqual((r["battery"][s.SLEEP], r["ac"][s.SLEEP]), (0, 20))

    def test_power_source(self):
        self.assertEqual((self.b.current_source(), self.b.has_battery()), (s.AC, False))
        self.supply("mouse", type="Battery", status="Discharging", scope="Device")
        self.assertEqual((self.b.current_source(), self.b.has_battery()), (s.AC, False))
        self.supply("BAT0", type="Battery", status="Discharging")
        self.assertEqual((self.b.current_source(), self.b.has_battery()), (s.BATTERY, True))
        self.supply("AC", type="Mains", online="1")
        self.assertEqual(self.b.current_source(), s.AC)

    def test_bad_arguments_change_nothing(self):
        before = dict(self.db)
        for bad in ({}, {"sleep_minutes": 0.5}, {"sleep_minutes": 1441}, {"sleep_minutes": "5"},
                    {"sleep_minutes": True}, {"sleep_minutes": 5, "power_source": "x"},
                    {"sleep_minutes": 5, "power_source": []}, {"sleep_minutes": 5, "foo": 1},
                    {"screen_off_minutes": 5, "sleep_minutes": -1}, {"sleep_minutes": float("nan")}):
            self.assertIsInstance(call(self.b, "set_power_timeouts", **bad), str, bad)
        self.assertEqual(self.db, before)


class Usage(unittest.TestCase):
    def usage(self, system, output="", sysfs="/none", nvidia=None):
        fake = types.SimpleNamespace(cpu_percent=lambda: 12.5, virtual_memory=lambda: types.SimpleNamespace(
            percent=40.0, total=16 * 2 ** 30, available=10 * 2 ** 30))
        with mock.patch.dict(sys.modules, psutil=fake), mock.patch("shutil.which", return_value=nvidia):
            return overlay.Usage(lambda *cmd: output, system, sysfs)

    def test_mac_gpu(self):
        text = '"PerformanceStatistics" = {"Device Utilization %"=37,"Renderer Utilization %"=30}'
        self.assertEqual(self.usage("Darwin", text).read(), {"cpu": 12.5, "ram": 40.0, "gpu": 37.0})
        self.assertIsNone(self.usage("Darwin").gpu())

    def test_linux_gpu(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertIsNone(self.usage("Linux", sysfs=tmp).gpu())
            card = Path(tmp, "class/drm/card1/device")
            card.mkdir(parents=True)
            (card / "gpu_busy_percent").write_text("21\n")
            self.assertEqual(self.usage("Linux", sysfs=tmp).gpu(), 21)
            self.assertEqual(self.usage("Linux", "5\n64\n", tmp, "nvidia-smi").gpu(), 64)
            power = Path(tmp, "bus/pci/drivers/nvidia/0000/power")
            power.mkdir(parents=True)
            (power / "runtime_status").write_text("suspended\n")
            self.assertEqual(self.usage("Linux", "64\n", tmp, "nvidia-smi").gpu(), 21)

    def test_bad_settings_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, "o.json")
            for text in ("", "[]", '{"opacity": "x", "cpu": 3, "foo": 1}', '{"background": "red"}',
                         '{"position": [1]}', '{"position": [1, "2"]}', '{"position": null}'):
                path.write_text(text)
                self.assertEqual(overlay.Overlay(path, None).settings, dict(overlay.DEFAULTS), text)
            path.write_text('{"opacity": 0}')
            self.assertEqual(overlay.Overlay(path, None).settings["opacity"], 20)

    def test_fit(self):
        screens = [(0, 25, 1000, 700), (1000, 0, 800, 600)]
        for position, expected in (((10, 50), [10, 50]), ((-5, 0), [0, 25]), ((1700, 590), [1634, 524]),
                                   ((5000, 5000), [1634, 524]), ((1200, 100), [1200, 100])):
            self.assertEqual(overlay.fit(position, (166, 76), screens), expected)

    def test_loop(self):
        """数值没变时不重画；改设置后立刻重画，但不重新采样。"""
        reads, shows = [], []
        with tempfile.TemporaryDirectory() as tmp:
            o = overlay.Overlay(Path(tmp, "o.json"), None)
            o.window = types.SimpleNamespace(scale=1, hide=lambda: None, show=lambda *a: shows.append(a))
            o.settings["visible"] = True
            steps = [lambda: False, lambda: o.change(background="#000000") or True, lambda: False]

            class Stop(Exception):
                pass

            def wait(_):
                if not steps:
                    raise Stop
                return steps.pop(0)()
            o.changed = types.SimpleNamespace(wait=wait, set=lambda: None, clear=lambda: None)
            usage = types.SimpleNamespace(read=lambda items: reads.append(items) or {i: 10.2 for i in items},
                                          gpu=lambda: reads.append("gpu"))
            with mock.patch.object(overlay, "draw", lambda *a: a), self.assertRaises(Stop):
                o._loop(usage)
        self.assertEqual(reads, [["cpu", "ram"], "gpu", ["cpu", "ram"], [], ["cpu", "ram"]])
        self.assertEqual([s[0][3] for s in shows], ["#181A20", "#000000"])
        self.assertEqual(shows[0][0][0], {"cpu": 10, "ram": 10, "gpu": None})

    def test_choose_color_mac(self):
        got = []
        with mock.patch("platform.system", return_value="Darwin"):
            overlay.choose_color("#181A20", lambda *cmd: got.append(cmd[-1]) or "4626, 12336, 23644\n", got.append)
            self.assertEqual(got, ["choose color default color {6168, 6682, 8224}", "#12305C"])

            def cancel(*cmd):
                raise RuntimeError("execution error: User canceled. (-128)")
            overlay.choose_color("#181A20", cancel, self.fail)

    @unittest.skipUnless(importlib.util.find_spec("PIL"), "Pillow is not installed")
    def test_draw(self):
        img = overlay.draw({"cpu": 50, "gpu": None}, 50, 2)
        self.assertEqual(img.size, (332, 112))
        self.assertEqual((img.getpixel((0, 0))[3], img.getpixel((166, 6))[3]), (0, 128))
        self.assertEqual(img.getpixel((100, 36))[:3], (74, 201, 126))
        light = overlay.draw({"gpu": None}, 100, 1, "#FFFFFF")
        self.assertEqual(light.getpixel((80, 4)), (255, 255, 255, 255))
        self.assertLess(light.getpixel((80, 18))[0], 230)      # 浅色背景上的进度条底色要更深


class Other(unittest.TestCase):
    def test_protocol(self):
        def rpc(**m):
            return s.handle(json.dumps(m))
        self.assertIsNone(rpc(method="notifications/initialized"))
        self.assertEqual(rpc(id=0, method="initialize", params={"protocolVersion": "2025-06-18"})
                         ["result"]["protocolVersion"], "2025-06-18")
        self.assertEqual(rpc(id=1, method="nope")["error"]["code"], -32601)
        self.assertEqual(rpc(id=1, method="tools/call", params={"name": "x"})["error"]["code"], -32602)
        self.assertEqual(s.handle("garbage")["error"]["code"], -32700)
        self.assertEqual(s.handle("[]")["error"]["code"], -32600)

    def test_detect(self):
        for system, desktop, ok in (("Darwin", "", True), ("Linux", "ubuntu:GNOME", True),
                                    ("Linux", "KDE", False), ("Windows", "", False)):
            with mock.patch("platform.system", return_value=system), \
                 mock.patch("shutil.which", return_value="x"), \
                 mock.patch.dict(os.environ, XDG_CURRENT_DESKTOP=desktop):
                if ok:
                    s.detect_backend()
                else:
                    self.assertRaises(s.PowerError, s.detect_backend)

    def test_translations_are_complete(self):
        en = s.STRINGS["en"]
        for code, table in s.STRINGS.items():
            self.assertEqual(set(table), set(en), code)
            for key in en:
                self.assertEqual(sorted(re.findall(r"{\d}", table[key])), sorted(re.findall(r"{\d}", en[key])), (code, key))

    def test_bundled_environment_is_not_leaked(self):
        env = {"LD_LIBRARY_PATH": "/tmp/_MEI1", "LD_LIBRARY_PATH_ORIG": "/opt/lib", "GIO_MODULE_DIR": "/tmp/_MEI1/gio",
               "XDG_DATA_DIRS": os.pathsep.join(["/tmp/_MEI1/share", "/usr/share"]), "HOME": "/home/x"}
        with mock.patch.dict(os.environ, env, clear=True), mock.patch.object(sys, "_MEIPASS", "/tmp/_MEI1", create=True):
            child = s.child_env()
        self.assertEqual(child["LD_LIBRARY_PATH"], "/opt/lib")
        self.assertNotIn("GIO_MODULE_DIR", child)
        self.assertEqual(child["XDG_DATA_DIRS"], "/usr/share")

    def test_match_language(self):
        for name, code in (("zh-Hans-CN", "zh-CN"), ("zh_CN.UTF-8", "zh-CN"), ("zh-Hant-HK", "zh-TW"), ("zh_TW", "zh-TW"),
                           ("ja_JP.UTF-8", "ja"), ("en-GB", "en"), ("fr_FR", None), ("C", None), ("", None)):
            self.assertEqual(s.match_language(name), code, name)

    def test_tray_menu_and_language_switch(self):
        """用假的 pystray 检查菜单文字、预设和切换语言。"""
        class Item:
            def __init__(self, text, action, checked=None, radio=False):
                self._text, self.action, self.checked = text, action, checked

            @property
            def text(self):
                return self._text(self) if callable(self._text) else self._text

        class Menu(list):
            SEPARATOR = None

            def __init__(self, *items):
                super().__init__(i for i in items if i)

        class Icon:
            HAS_MENU, HAS_NOTIFICATION = True, False

            def __init__(self, name, image, title, menu):
                self.title, self.menu = title, menu

            def update_menu(self):
                pass

        class Backend:
            shared_screen, data = False, {s.AC: {s.SCREEN: 5, s.SLEEP: 60}, s.BATTERY: {s.SCREEN: 1, s.SLEEP: 0}}
            get = lambda self, source: dict(self.data[source])
            has_battery = lambda self: True
            current_source = lambda self: s.AC

        fake = types.SimpleNamespace(Icon=Icon, Menu=Menu, MenuItem=Item)
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(sys.modules, pystray=fake), \
             mock.patch.object(s, "make_image"), mock.patch.object(s, "config_dir", lambda: Path(tmp) / "x"), \
             mock.patch.object(s, "system_language", return_value="zh-CN"), mock.patch.object(s, "language", "zh-CN"):
            tray = s.Tray(Backend())
            self.assertEqual(tray.icon.title, "息屏 5 分钟 / 睡眠 1 小时（接电源）")
            self.assertEqual([i.text for i in tray.icon.menu][:4],
                             ["接电源 · 息屏：5 分钟", "接电源 · 睡眠：1 小时", "用电池 · 息屏：1 分钟", "用电池 · 睡眠：从不"])
            self.assertEqual([i.text for i in tray.icon.menu[0].action if i.checked(i)], ["5 分钟"])
            panel = tray.icon.menu[6].action
            self.assertEqual([i.text for i in panel], ["显示悬浮窗", "CPU", "内存", "显卡", "不透明度：80%", "背景颜色", "允许拖动位置", "恢复默认位置"])
            with mock.patch.object(tray.overlay, "start"):
                panel[3].action(tray.icon, None)               # 没显示时点某一项 = 打开悬浮窗
                self.assertTrue(panel[0].checked(None) and panel[3].checked(None))
                panel[3].action(tray.icon, None)
                panel[0].action(tray.icon, None)
            colors = {i.text: i for i in panel[5].action}
            colors["深蓝"].action(tray.icon, None)
            self.assertEqual([k for k, i in colors.items() if i.checked(None)], ["深蓝"])
            tray.change_overlay(position=[5, 6], background="#010203")
            self.assertEqual([k for k, i in colors.items() if i.checked(None)], ["自定义…"])
            self.assertEqual(overlay.Overlay(tray.overlay.path, None).settings["position"], [5, 6])
            panel[7].action(tray.icon, None)
            self.assertEqual(tray.overlay.settings["position"], [])
            panel[6].action(tray.icon, None)
            self.assertTrue(panel[6].checked(None))
            {i.text: i for i in panel[4].action}["30%"].action(tray.icon, None)
            self.assertEqual(panel[4].text, "不透明度：30%")
            self.assertFalse(panel[3].checked(None))
            saved = overlay.Overlay(Path(tmp) / "x/overlay.json", None).settings
            self.assertEqual((saved["visible"], saved["ram"], saved["gpu"], saved["opacity"]), (False, True, False, 30))
            langs = {i.text: i for i in tray.icon.menu[7].action}
            langs["English"].action(tray.icon, None)
            self.assertEqual(s.language_choice(), "en")
            self.assertEqual(tray.icon.title, "Screen off 5 min / Sleep 1 hour (Plugged in)")
            self.assertEqual(tray.icon.menu[0].text, "Plugged in · Screen off: 5 min")
            {i.text: i for i in tray.icon.menu[7].action}["System default"].action(tray.icon, None)
            self.assertIsNone(s.language_choice())
            self.assertEqual(s.language, "zh-CN")

    def test_autostart_content(self):
        with mock.patch("platform.system", return_value="Darwin"):
            self.assertTrue(plistlib.loads(s.autostart_content())["RunAtLoad"])
        with mock.patch("platform.system", return_value="Linux"), \
             mock.patch("sys.executable", "/opt/a b$/py"):
            self.assertIn('Exec="/opt/a b\\\\$/py" "', s.autostart_content().decode())


if __name__ == "__main__":
    unittest.main()
