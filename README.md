# 息屏睡眠助手 · Screen Sleep Tray

[English](README.en.md)

常驻托盘的小工具，快速调整电脑的**息屏时间**和**睡眠时间**，还可以在屏幕右上角显示 CPU、内存和显卡的使用率，并支持通过 MCP 让 AI 助手调用。

界面支持简体中文、繁体中文、英文和日文，默认跟随系统，也可以在右键菜单里切换。

## 下载安装

在 [Releases](https://github.com/mz1874/screen-sleep-tray/releases) 下载对应的文件，不需要安装 Python 或其他运行环境：

| 系统 | 文件 | 用法 |
| --- | --- | --- |
| Windows 10 / 11 | `ScreenSleepTray.exe` | 双击运行 |
| macOS 13+（Apple 芯片） | `Screen-Sleep-Tray-arm64.dmg` | 打开后拖进“应用程序” |
| macOS 13+（Intel） | `Screen-Sleep-Tray-x86_64.dmg` | 打开后拖进“应用程序” |
| Ubuntu 22.04+ / Debian 12+（GNOME） | `screen-sleep-tray_amd64.deb` 或 `_arm64.deb` | 双击安装，或 `sudo apt install ./文件名.deb` |
| 其他 Linux（GNOME） | `screen-sleep-tray-linux-amd64` 或 `-arm64` | 免安装：允许文件作为程序执行后直接运行 |

- **首次打开的安全提示**：程序没有购买代码签名证书。macOS 会拦截第一次打开，请到“系统设置 → 隐私与安全性”点“仍要打开”；Windows 可能显示 SmartScreen 提示，点“更多信息 → 仍要运行”。
- **macOS** 每次修改设置都会要求输入管理员密码，这是系统的限制。
- **Linux** 目前只支持 GNOME。Ubuntu 自带托盘图标支持，其他发行版可能需要先启用 AppIndicator 扩展。GNOME 的息屏时间不区分接电源和用电池，改一个会同时改变另一个。
- **Windows 8 / 8.1** 应可直接运行，**Windows 7 SP1** 需要先安装 .NET Framework 4.x，均未实测。由组策略锁定的电脑无法修改，程序会给出提示。

## 使用

- 右键（macOS 为点击）图标：选择预设时间、开机自动启动、获取 MCP 配置、切换语言、退出
- Windows 还可以悬停查看当前设置，或左键打开设置窗口输入任意分钟数（0 = 从不）

### 性能悬浮窗

在托盘菜单的“性能悬浮窗”里打开后，屏幕右上角会显示使用率，每秒更新（显卡每 2–3 秒）。默认关闭。

- 可以分别开关 CPU、内存（RAM）、显卡（GPU）
- 不透明度可选 20%–100%，背景颜色可选预设或自定义
- 勾选“允许拖动位置”后可以用鼠标拖到任意位置（支持多显示器），取消勾选即锁定；“恢复默认位置”回到右上角
- 始终置顶；锁定时鼠标可以穿透，不影响点击下面的窗口
- 读不到显卡使用率时显示“--”：Windows 需要 Windows 10 1709 以上；Linux 支持 AMD 和 NVIDIA，暂不支持 Intel 核显

Windows 11 默认会把新图标收进任务栏的“^”，拖出来即可一直显示。

## MCP

使用 stdio 传输，由客户端自动启动，托盘程序不必同时运行。

- Windows / macOS：在托盘菜单中选择“复制 MCP 配置”
- Linux：在托盘菜单中选择“查看 MCP 配置”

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
| `get_system_usage` | 无 | 读取 CPU、内存、显卡使用率 |
| `get_power_timeouts` | 无 | 读取当前设置 |
| `set_power_timeouts` | `screen_off_minutes`、`sleep_minutes`（0 = 从不，或 1–1440，至少给一个）；`power_source`：`current`（默认）/ `ac` / `battery` / `both` | 修改设置，立即生效 |

移动程序后，需要更新客户端里的路径，并重新勾选“开机自动启动”。

## 参与开发

- 翻译在 [mac-linux/strings.json](mac-linux/strings.json)，两个版本共用。新增语言只需加一组同样的键。
- Windows：运行 `powershell -ExecutionPolicy Bypass -File .\build.ps1`，使用系统自带的编译器。
- macOS / Linux：运行 `bash mac-linux/build.sh` 生成安装包，所需依赖见脚本开头。
- 单元测试：`python3 -m unittest discover tests`
- 推送 `v*` 标签后，GitHub Actions 会自动测试并发布所有安装包。

## 许可证

[MIT](LICENSE)
