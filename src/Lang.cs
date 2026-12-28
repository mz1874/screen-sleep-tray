using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Reflection;
using System.Text;
using Microsoft.Win32;

namespace ScreenSleepTray
{
    /// <summary>界面语言。翻译在 mac-linux/strings.json 中，编译时嵌入 exe，与 macOS / Linux 版共用。</summary>
    static class Lang
    {
        const string SettingsKey = @"Software\ScreenSleepTray";
        const string Fallback = "en";
        static readonly Dictionary<string, Dictionary<string, string>> All = Load();

        /// <summary>当前使用的语言代码。</summary>
        public static string Current = Fallback;

        static Dictionary<string, Dictionary<string, string>> Load()
        {
            using (Stream s = Assembly.GetExecutingAssembly().GetManifestResourceStream("strings.json"))
            using (StreamReader r = new StreamReader(s, Encoding.UTF8))
                return Parse(r.ReadToEnd());
        }

        /// <summary>
        /// 只解析 {"语言": {"键": "文字"}} 这一种格式。
        /// 不用 JavaScriptSerializer：它会加载整套 System.Web，让常驻内存明显变大。
        /// </summary>
        static Dictionary<string, Dictionary<string, string>> Parse(string json)
        {
            Dictionary<string, Dictionary<string, string>> all = new Dictionary<string, Dictionary<string, string>>();
            Dictionary<string, string> language = null;
            string key = null;
            StringBuilder text = new StringBuilder();
            for (int i = 0; i < json.Length; i++)
            {
                if (json[i] == '{' && key != null) { all[key] = language = new Dictionary<string, string>(); key = null; }
                if (json[i] != '"') continue;
                text.Length = 0;
                while (json[++i] != '"')
                {
                    if (json[i] != '\\') { text.Append(json[i]); continue; }
                    char c = json[++i];
                    if (c == 'u') { text.Append((char)Convert.ToInt32(json.Substring(i + 1, 4), 16)); i += 4; }
                    else text.Append(c == 'n' ? '\n' : c == 't' ? '\t' : c);
                }
                if (key == null) key = text.ToString();
                else { language[key] = text.ToString(); key = null; }
            }
            return all;
        }

        public static IEnumerable<string> Codes { get { return All.Keys; } }
        public static string NameOf(string code) { return All[code]["_name"]; }

        public static string T(string key, params object[] args)
        {
            string text = All[Current][key];
            return args.Length == 0 ? text : string.Format(text, args);
        }

        /// <summary>用户手动选择的语言；null 表示跟随系统。</summary>
        public static string Choice
        {
            get
            {
                using (RegistryKey k = Registry.CurrentUser.OpenSubKey(SettingsKey))
                {
                    string code = k == null ? null : k.GetValue("Language") as string;
                    return code != null && All.ContainsKey(code) ? code : null;
                }
            }
            set
            {
                using (RegistryKey k = Registry.CurrentUser.CreateSubKey(SettingsKey))
                {
                    if (value == null) k.DeleteValue("Language", false);
                    else k.SetValue("Language", value);
                }
                Current = value ?? FromCulture(CultureInfo.CurrentUICulture.Name);
            }
        }

        public static void Init()
        {
            Current = Choice ?? FromCulture(CultureInfo.CurrentUICulture.Name);
        }

        public static string FromCulture(string name)
        {
            string n = name.ToLowerInvariant();
            if (n == "zh" || n.StartsWith("zh-"))
                return n.Contains("hant") || n.EndsWith("-tw") || n.EndsWith("-hk") || n.EndsWith("-mo") ? "zh-TW" : "zh-CN";
            string primary = n.Split('-')[0];
            return All.ContainsKey(primary) ? primary : Fallback;
        }
    }
}
