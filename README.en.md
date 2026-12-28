# Screen Sleep Tray

[中文](README.md)

A small tray tool for changing how long your computer idles before the **screen turns off** and before it **sleeps**. It can also show CPU, memory and GPU usage in the top-right corner of the screen. AI assistants can use it through MCP.

The interface is available in English, Simplified Chinese, Traditional Chinese and Japanese. It follows the system language, and you can switch in the right-click menu.

## Download

Get the file for your system from [Releases](https://github.com/mz1874/screen-sleep-tray/releases). You don't need Python or any other runtime:

| System | File | How to use |
| --- | --- | --- |
| Windows 10 / 11 | `ScreenSleepTray.exe` | Double-click to run |
| macOS 13+ (Apple silicon) | `Screen-Sleep-Tray-arm64.dmg` | Open it and drag the app to Applications |
| macOS 13+ (Intel) | `Screen-Sleep-Tray-x86_64.dmg` | Open it and drag the app to Applications |
| Ubuntu 22.04+ / Debian 12+ (GNOME) | `screen-sleep-tray_amd64.deb` or `_arm64.deb` | Double-click, or `sudo apt install ./FILE.deb` |
| Other Linux (GNOME) | `screen-sleep-tray-linux-amd64` or `-arm64` | No install: mark it as executable and run it |

- **First launch**: the program is not signed with a paid certificate. macOS blocks the first launch; go to System Settings → Privacy & Security and click "Open Anyway". Windows may show SmartScreen; choose "More info → Run anyway".
- **macOS** asks for an administrator password on every change. This is a system restriction.
- **Linux** support is limited to GNOME. Ubuntu shows tray icons out of the box; other distributions may need the AppIndicator extension. GNOME has a single screen-off timeout for plugged in and battery, so changing one changes both.
- **Windows 8 / 8.1** should run as is, and **Windows 7 SP1** needs .NET Framework 4.x first; neither is tested. Settings locked by Group Policy can't be changed, and the tool tells you so.

## Usage

- Right-click the icon (click on macOS): presets, start at login, MCP config, language, exit
- On Windows you can also hover to see the current settings, or left-click to enter any number of minutes (0 = never)

### Performance overlay

Turn it on under "Performance overlay" in the tray menu to show usage in the top-right corner of the screen, updated every second (GPU every 2–3 seconds). It is off by default.

- Turn CPU, memory (RAM) and graphics (GPU) on or off individually
- Opacity from 20% to 100%, and a preset or custom background color
- Tick "Allow dragging" to move it anywhere with the mouse, including other monitors; untick it to lock it in place. "Reset position" returns it to the top-right corner
- Always on top. While locked, clicks pass through to the window below
- "--" means GPU usage isn't available: Windows needs Windows 10 1709 or later; Linux supports AMD and NVIDIA, but not Intel graphics yet

Windows 11 may hide new icons behind "^" on the taskbar; drag the icon out to keep it visible.

## MCP

The server uses the stdio transport and is started by your client, so the tray does not need to be running.

- Windows / macOS: choose "Copy MCP config" in the tray menu
- Linux: choose "Show MCP config" in the tray menu

Paste the result into your MCP client's config, for example:

```json
{
  "mcpServers": {
    "screen-sleep": {
      "command": "C:\\path\\to\\ScreenSleepTray.exe",
      "args": ["--mcp"]
    }
  }
}
```

| Tool | Arguments | What it does |
| --- | --- | --- |
| `get_system_usage` | none | Reads CPU, memory and GPU usage |
| `get_power_timeouts` | none | Reads the current settings |
| `set_power_timeouts` | `screen_off_minutes`, `sleep_minutes` (0 = never, or 1–1440; at least one); `power_source`: `current` (default) / `ac` / `battery` / `both` | Changes the settings immediately |

If you move the program, update the path in your client and turn "Start at login" on again.

## Development

- Translations live in [mac-linux/strings.json](mac-linux/strings.json), shared by both versions. To add a language, add a block with the same keys.
- Windows: run `powershell -ExecutionPolicy Bypass -File .\build.ps1`, which uses the compiler that ships with Windows.
- macOS / Linux: run `bash mac-linux/build.sh` to build the installers; prerequisites are listed at the top of the script.
- Unit tests: `python3 -m unittest discover tests`
- Pushing a `v*` tag makes GitHub Actions test and publish all installers.

## License

[MIT](LICENSE)
