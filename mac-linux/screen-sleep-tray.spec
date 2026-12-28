# PyInstaller 配置，由 build.sh 调用。macOS 生成 .app，Linux 生成单文件程序。
import re
import sys
from pathlib import Path

version = re.search(r'^VERSION = "(.+)"', Path(SPECPATH, "screen_sleep.py").read_text(encoding="utf-8"), re.M).group(1)
a = Analysis(["screen_sleep.py"], datas=[("strings.json", ".")], excludes=["tkinter", "numpy"])
pyz = PYZ(a.pure)

if sys.platform == "darwin":
    icon = "../src/app.ico"
    exe = EXE(pyz, a.scripts, exclude_binaries=True, name="screen-sleep-tray", console=False, icon=icon)
    BUNDLE(COLLECT(exe, a.binaries, a.datas), name="Screen Sleep Tray.app", icon=icon,
           bundle_identifier="io.github.mz1874.screen-sleep-tray", version=version,
           info_plist={"LSUIElement": True})      # 只在菜单栏显示，不占用程序坞
else:
    EXE(pyz, a.scripts, a.binaries, a.datas, name="screen-sleep-tray", console=True)
