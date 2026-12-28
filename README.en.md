# Screen Sleep Tray

[中文](README.md)

A small tray tool for changing how long your computer idles before the **screen turns off** and before it **sleeps**. AI assistants can use it too, through MCP.

The interface is available in English, Simplified Chinese, Traditional Chinese and Japanese. It follows the system language, and you can switch in the right-click menu.

## Supported systems

| System | Program | Notes |
| --- | --- | --- |
| Windows 10 / 11 (x64, x86, ARM64) | `ScreenSleepTray.exe` | Nothing to install |
| Windows 8 / 8.1 | same | Should run as is; not tested |
| Windows 7 SP1 | same | Needs .NET Framework 4.x installed first; not tested |
| macOS | `mac-linux/screen_sleep.py` | Needs Python 3.8+; macOS asks for an administrator password on each change |
| Linux (GNOME) | `mac-linux/screen_sleep.py` | Needs Python 3.8+; KDE and other desktops are not supported yet |

- Settings locked by Group Policy can't be changed; the tool tells you so.
- GNOME has a single screen-off timeout for plugged in and battery, so changing one changes both.

## Windows

Build with the compiler that ships with Windows, then double-click `ScreenSleepTray.exe`:

```powershell
powershell -ExecutionPolicy Bypass -File .\build.ps1
```

- Hover: see the current timeouts
- Left-click: open the settings window and enter any number of minutes (0 = never)
- Right-click: presets, start at login, copy MCP config, language, exit

Windows 11 may hide new icons behind "^" on the taskbar; drag the icon out to keep it visible.

## macOS

```bash
cd mac-linux
python3 -m venv .venv
.venv/bin/pip install pystray pillow
.venv/bin/python screen_sleep.py
```

## Linux (GNOME)

Ubuntu 23.04+ / Debian 12+:

```bash
sudo apt install python3-pystray python3-pil
/usr/bin/python3 mac-linux/screen_sleep.py
```

Ubuntu shows tray icons out of the box; GNOME on other distributions may need the AppIndicator extension.

On macOS and Linux the tray menu offers presets only; use MCP for other values.

## MCP

The server uses the stdio transport and is started by your client, so the tray does not need to be running. MCP mode does not need pystray or Pillow.

- Windows: right-click the tray icon → "Copy MCP config"
- macOS / Linux: run `python3 mac-linux/screen_sleep.py --mcp-config`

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
| `get_power_timeouts` | none | Reads the current settings |
| `set_power_timeouts` | `screen_off_minutes`, `sleep_minutes` (0 = never, or 1–1440; at least one); `power_source`: `current` (default) / `ac` / `battery` / `both` | Changes the settings immediately |

If you move the program, update the path in your client and turn "Start at login" on again.

## Development

- Translations live in [mac-linux/strings.json](mac-linux/strings.json), shared by both versions. To add a language, add a block with the same keys.
- Unit tests: `python3 -m unittest discover tests`

## License

[MIT](LICENSE)
