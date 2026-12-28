#!/bin/bash
# 打包成用户可以直接安装的程序，输出到 dist/。需要在目标系统上运行。
#   macOS: Screen-Sleep-Tray-<架构>.dmg
#   Linux: screen-sleep-tray_<架构>.deb 和免安装的 screen-sleep-tray-linux-<架构>
# Linux 需要先安装：python3-venv python3-gi python3-gi-cairo gir1.2-gtk-3.0 gir1.2-ayatanaappindicator3-0.1 binutils
set -euo pipefail
cd "$(dirname "$0")"
out="$PWD/../dist"
work="$PWD/../build"
rm -rf "$out" "$work"
mkdir -p "$out" "$work"

# Linux 的 GTK 绑定来自系统软件包，所以虚拟环境要能看到它们
[ "$(uname)" = Linux ] && python3 -m venv --system-site-packages "$work/venv" || python3 -m venv "$work/venv"
"$work/venv/bin/pip" install --quiet pyinstaller pystray pillow psutil
"$work/venv/bin/python" -m PyInstaller --noconfirm --distpath "$work/app" --workpath "$work/tmp" screen-sleep-tray.spec
version=$(sed -n 's/^VERSION = "\(.*\)"/\1/p' screen_sleep.py)

if [ "$(uname)" = Darwin ]; then
    mkdir "$work/dmg"
    cp -R "$work/app/Screen Sleep Tray.app" "$work/dmg/"
    ln -s /Applications "$work/dmg/Applications"
    hdiutil create -quiet -volname "Screen Sleep Tray" -srcfolder "$work/dmg" -format UDZO \
        "$out/Screen-Sleep-Tray-$(uname -m).dmg"
else
    arch=$(dpkg --print-architecture)
    root="$work/deb"
    install -Dm755 "$work/app/screen-sleep-tray" "$root/usr/bin/screen-sleep-tray"
    install -Dm644 screen-sleep-tray.desktop "$root/usr/share/applications/screen-sleep-tray.desktop"
    install -Dm644 ../LICENSE "$root/usr/share/doc/screen-sleep-tray/copyright"
    mkdir -p "$root/usr/share/icons/hicolor/256x256/apps" "$root/DEBIAN"
    "$work/venv/bin/python" -c 'import sys; from PIL import Image; Image.open(sys.argv[1]).save(sys.argv[2])' \
        ../src/app.ico "$root/usr/share/icons/hicolor/256x256/apps/screen-sleep-tray.png"
    cat > "$root/DEBIAN/control" <<CONTROL
Package: screen-sleep-tray
Version: $version
Architecture: $arch
Maintainer: Screen Sleep Tray contributors <noreply@github.com>
Section: utils
Priority: optional
Depends: libc6 (>= 2.35), libglib2.0-bin, xdg-utils
Suggests: gnome-shell-extension-appindicator
Homepage: https://github.com/mz1874/screen-sleep-tray
Description: Change screen-off and sleep timeouts from the tray
 A small tray tool for GNOME, with an MCP server for AI assistants.
CONTROL
    dpkg-deb --root-owner-group -Zxz --build "$root" "$out/screen-sleep-tray_$arch.deb"
    cp "$work/app/screen-sleep-tray" "$out/screen-sleep-tray-linux-$arch"
fi
ls -l "$out"
