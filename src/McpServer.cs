using System;
using System.Collections;
using System.Collections.Generic;
using System.IO;
using System.Text;
using System.Threading;
using System.Web.Script.Serialization;

namespace ScreenSleepTray
{
    using Obj = Dictionary<string, object>;

    /// <summary>MCP 服务（stdio 传输：每行一条 JSON-RPC 消息）。面向模型的文字固定用英文，不随界面语言变化。</summary>
    static class McpServer
    {
        static readonly string[] Versions = { "2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05" };
        static readonly JavaScriptSerializer Json = new JavaScriptSerializer();

        class RpcException : Exception
        {
            public readonly int Code;
            public RpcException(int code, string message) : base(message) { Code = code; }
        }

        public static void Run()
        {
            UTF8Encoding utf8 = new UTF8Encoding(false);
            using (StreamReader input = new StreamReader(Console.OpenStandardInput(), utf8))
            using (StreamWriter output = new StreamWriter(Console.OpenStandardOutput(), utf8))
            {
                output.NewLine = "\n";
                output.AutoFlush = true;
                string line;
                while ((line = input.ReadLine()) != null)
                {
                    if (line.Trim().Length == 0) continue;
                    Obj reply = Handle(line);
                    if (reply != null) output.WriteLine(Json.Serialize(reply));
                }
            }
        }

        static Obj Handle(string line)
        {
            object parsed;
            try { parsed = Json.DeserializeObject(line); }
            catch (Exception) { return Error(null, -32700, "Parse error"); }

            Obj msg = parsed as Obj;
            if (msg == null) return Error(null, -32600, "Invalid Request");
            string method = Value(msg, "method") as string;
            if (!msg.ContainsKey("id")) return null;     // 通知，无需回复
            object id = msg["id"];
            if (method == null) return Error(id, -32600, "Invalid Request");

            try
            {
                object result = Dispatch(method, Value(msg, "params") as Obj ?? new Obj());
                return new Obj { { "jsonrpc", "2.0" }, { "id", id }, { "result", result } };
            }
            catch (RpcException e) { return Error(id, e.Code, e.Message); }
            catch (Exception e) { return Error(id, -32603, e.Message); }
        }

        static object Dispatch(string method, Obj p)
        {
            switch (method)
            {
                case "initialize":
                    string wanted = Value(p, "protocolVersion") as string;
                    return new Obj {
                        { "protocolVersion", Array.IndexOf(Versions, wanted) >= 0 ? wanted : Versions[0] },
                        { "capabilities", new Obj { { "tools", new Obj() } } },
                        { "serverInfo", new Obj { { "name", "screen-sleep-tray" }, { "version", "1.5.0" } } }
                    };
                case "ping":
                    return new Obj();
                case "tools/list":
                    return new Obj { { "tools", Tools() } };
                case "tools/call":
                    return CallTool(Value(p, "name") as string, Value(p, "arguments") as Obj ?? new Obj());
                default:
                    throw new RpcException(-32601, "Method not found: " + method);
            }
        }

        static object[] Tools()
        {
            return new object[] {
                new Obj {
                    { "name", "get_system_usage" },
                    { "description", "Read current CPU, memory and GPU usage of this computer in percent, averaged over about half a second. gpu_percent is null when the system does not report it." },
                    { "inputSchema", new Obj { { "type", "object" }, { "properties", new Obj() }, { "additionalProperties", false } } },
                    { "annotations", new Obj { { "readOnlyHint", true }, { "openWorldHint", false } } }
                },
                new Obj {
                    { "name", "get_power_timeouts" },
                    { "description", "Read how long this computer idles before the screen turns off and before it sleeps, in minutes (0 = never), for plugged in (ac) and on battery (battery)." },
                    { "inputSchema", new Obj { { "type", "object" }, { "properties", new Obj() }, { "additionalProperties", false } } },
                    { "annotations", new Obj { { "readOnlyHint", true }, { "openWorldHint", false } } }
                },
                new Obj {
                    { "name", "set_power_timeouts" },
                    { "description", "Set this computer's screen-off and/or sleep timeout. Takes effect immediately. Give at least one timeout; omitted ones stay unchanged. Returns all settings after the change." },
                    { "inputSchema", new Obj {
                        { "type", "object" },
                        { "properties", new Obj {
                            { "screen_off_minutes", Minutes("Idle minutes before the screen turns off") },
                            { "sleep_minutes", Minutes("Idle minutes before the computer sleeps") },
                            { "power_source", new Obj {
                                { "type", "string" },
                                { "enum", new[] { "current", "ac", "battery", "both" } },
                                { "default", "current" },
                                { "description", "Which power state to change: current = the one in use now (default), ac = plugged in, battery = on battery, both" }
                            } }
                        } },
                        { "additionalProperties", false }
                    } },
                    { "annotations", new Obj { { "readOnlyHint", false }, { "destructiveHint", false }, { "idempotentHint", true }, { "openWorldHint", false } } }
                }
            };
        }

        static Obj Minutes(string text)
        {
            return new Obj { { "type", "number" }, { "minimum", 0 }, { "maximum", 1440 },
                             { "description", text + ". 0 = never, otherwise 1 to 1440." } };
        }

        static object CallTool(string name, Obj args)
        {
            if (name != "get_system_usage" && name != "get_power_timeouts" && name != "set_power_timeouts")
                throw new RpcException(-32602, "Unknown tool: " + name);
            try
            {
                if (name == "get_system_usage") return ToolResult(Json.Serialize(Usage()), false);
                if (name == "set_power_timeouts") Apply(args);
                return ToolResult(Json.Serialize(Snapshot()), false);
            }
            catch (Exception e) { return ToolResult(e.Message, true); }
        }

        static Obj Usage()
        {
            using (SystemUsage u = new SystemUsage())
            {
                u.Update();
                Thread.Sleep(500);
                u.Update();
                return new Obj {
                    { "cpu_percent", Round(u.Cpu) },
                    { "ram_percent", Round(u.Ram) },
                    { "ram_used_gb", Round(u.RamUsed / 1073741824.0) },
                    { "ram_total_gb", Round(u.RamTotal / 1073741824.0) },
                    { "gpu_percent", Round(u.Gpu) }
                };
            }
        }

        static object Round(double? v) { return v == null ? null : (object)Math.Round(v.Value, 1); }

        static void Apply(Obj args)
        {
            foreach (string key in args.Keys)
                if (key != "screen_off_minutes" && key != "sleep_minutes" && key != "power_source")
                    throw new ArgumentException("Unknown argument: " + key);

            // 先校验全部参数，再写入，避免只改了一半
            uint? screen = ReadSeconds(args, "screen_off_minutes");
            uint? sleep = ReadSeconds(args, "sleep_minutes");
            if (screen == null && sleep == null)
                throw new ArgumentException("Give at least one of screen_off_minutes and sleep_minutes");

            Source[] targets;
            object source = Value(args, "power_source") ?? "current";
            switch (source as string)
            {
                case "current": targets = new[] { PowerSettings.CurrentSource }; break;
                case "ac": targets = new[] { Source.AC }; break;
                case "battery": targets = new[] { Source.Battery }; break;
                case "both": targets = new[] { Source.AC, Source.Battery }; break;
                default: throw new ArgumentException("power_source must be current, ac, battery or both");
            }

            foreach (Source t in targets)
            {
                if (screen != null) PowerSettings.Set(Timeout.ScreenOff, t, screen.Value);
                if (sleep != null) PowerSettings.Set(Timeout.Sleep, t, sleep.Value);
            }
        }

        static uint? ReadSeconds(Obj args, string key)
        {
            object raw = Value(args, key);
            if (raw == null) return null;
            if (!(raw is int || raw is long || raw is decimal || raw is double))
                throw new ArgumentException(key + " must be a number");
            double minutes = Convert.ToDouble(raw);
            if (minutes != 0 && !(minutes >= 1 && minutes <= 1440))
                throw new ArgumentException(key + " must be 0 (never) or between 1 and 1440 minutes");
            return (uint)Math.Round(minutes * 60);
        }

        static Obj Snapshot()
        {
            return new Obj {
                { "current_power_source", PowerSettings.CurrentSource == Source.AC ? "ac" : "battery" },
                { "has_battery", PowerSettings.HasBattery },
                { "sleep_supported", PowerSettings.SleepSupported },
                { "ac", Group(Source.AC) },
                { "battery", Group(Source.Battery) },
                { "note", "Values are minutes; 0 = never" }
            };
        }

        static Obj Group(Source s)
        {
            return new Obj {
                { "screen_off_minutes", Math.Round(PowerSettings.Get(Timeout.ScreenOff, s) / 60.0, 2) },
                { "sleep_minutes", Math.Round(PowerSettings.Get(Timeout.Sleep, s) / 60.0, 2) }
            };
        }

        static Obj ToolResult(string text, bool isError)
        {
            return new Obj {
                { "content", new object[] { new Obj { { "type", "text" }, { "text", text } } } },
                { "isError", isError }
            };
        }

        static Obj Error(object id, int code, string message)
        {
            return new Obj { { "jsonrpc", "2.0" }, { "id", id },
                             { "error", new Obj { { "code", code }, { "message", message } } } };
        }

        static object Value(Obj o, string key)
        {
            object v;
            return o.TryGetValue(key, out v) ? v : null;
        }
    }
}
