"""在真实系统上冒烟测试（会短暂修改再恢复电源设置，供 CI 使用）。

    python tests/smoke.py mcp  <启动命令...>   通过 MCP 读取、修改、核对、恢复
    python tests/smoke.py tray <启动命令...>   启动托盘，确认 10 秒后仍在运行且没有报错
"""
import json
import os
import signal
import subprocess
import sys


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


def uses_appindicator(group):
    for pid in filter(str.isdigit, os.listdir("/proc")):
        try:
            if os.getpgid(int(pid)) == group and "appindicator" in open("/proc/%s/maps" % pid).read():
                return True
        except OSError:
            pass
    return False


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


{"mcp": mcp, "tray": tray}[sys.argv[1]](sys.argv[2:])
print("OK")
