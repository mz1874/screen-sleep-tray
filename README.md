# 息屏睡眠助手 · Screen Sleep Tray

[English](README.en.md)

常驻托盘的小工具，快速调整电脑的**息屏时间**和**睡眠时间**，并支持通过 MCP 让 AI 助手调用。

界面支持简体中文、繁体中文、英文和日文，默认跟随系统，也可以在右键菜单里切换。

## 支持的系统

| 系统 | 程序 | 说明 |
| --- | --- | --- |
| Windows 10 / 11（x64、x86、ARM64） | `ScreenSleepTray.exe` | 无需安装任何东西 |
| Windows 8 / 8.1 | 同上 | 应可直接运行，未实测 |
| Windows 7 SP1 | 同上 | 需要先安装 .NET Framework 4.x，未实测 |
| macOS | `mac-linux/screen_sleep.py` | 需要 Python 3.8+；修改设置时系统会要求输入管理员密码 |
| Linux（GNOME） | `mac-linux/screen_sleep.py` | 需要 Python 3.8+；暂不支持 KDE 等其他桌面 |

- 由公司组策略锁定的 Windows 电脑无法修改，程序会给出提示。
- GNOME 的息屏时间不区分接电源和用电池，改一个会同时改变另一个。

## Windows

编译（使用系统自带的编译器，无需安装开发工具），然后双击生成的 `ScreenSleepTray.exe`：

```powershell
powershell -ExecutionPolicy Bypass -File .\build.ps1
```

- 悬停：显示当前的息屏 / 睡眠时间
- 左键：打开设置窗口，输入任意分钟数（0 = 从不）
- 右键：选择预设时间、开机自动启动、复制 MCP 配置、切换语言、退出

Windows 11 默认会把新图标收进任务栏的“^”，拖出来即可一直显示。

## macOS

```bash
cd mac-linux
python3 -m venv .venv
.venv/bin/pip install pystray pillow
.venv/bin/python screen_sleep.py
```

## Linux（GNOME）

Ubuntu 23.04+ / Debian 12+：

```bash
sudo apt install python3-pystray python3-pil
/usr/bin/python3 mac-linux/screen_sleep.py
```

Ubuntu 自带托盘图标支持；其他发行版的 GNOME 可能需要先启用 AppIndicator 扩展。

macOS / Linux 的托盘菜单只提供预设时间，其他分钟数可以通过 MCP 设置。

## MCP

使用 stdio 传输，由客户端自动启动，托盘程序不必同时运行。MCP 本身不需要 pystray 和 Pillow。

- Windows：右键托盘图标 →“复制 MCP 配置”
- macOS / Linux：运行 `python3 mac-linux/screen_sleep.py --mcp-config`

把得到的配置粘贴到 MCP 客户端，例如：

```json
{
  "mcpServers": {
    "screen-sleep": {
      "command": "C:\\你的路径\\ScreenSleepTray.exe",
      "args": ["--mcp"]
    }
  }
}
```

| 工具 | 参数 | 作用 |
| --- | --- | --- |
| `get_power_timeouts` | 无 | 读取当前设置 |
| `set_power_timeouts` | `screen_off_minutes`、`sleep_minutes`（0 = 从不，或 1–1440，至少给一个）；`power_source`：`current`（默认）/ `ac` / `battery` / `both` | 修改设置，立即生效 |

移动程序后，需要更新客户端里的路径，并重新勾选“开机自动启动”。

## 参与开发

- 翻译在 [mac-linux/strings.json](mac-linux/strings.json)，两个版本共用。新增语言只需加一组同样的键。
- 单元测试：`python3 -m unittest discover tests`

## 许可证

[MIT](LICENSE)
