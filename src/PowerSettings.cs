using System;
using System.ComponentModel;
using System.Runtime.InteropServices;
using System.Windows.Forms;

namespace ScreenSleepTray
{
    enum Timeout { ScreenOff, Sleep }
    enum Source { AC, Battery }

    /// <summary>读写当前电源计划中的息屏 / 睡眠超时（单位：秒，0 = 从不）。</summary>
    static class PowerSettings
    {
        static Guid SubVideo = new Guid("7516b95f-f776-4464-8c53-06167f40cc99");
        static Guid VideoIdle = new Guid("3c0bc021-c8a8-4e07-a973-6b14cbcb2b7e");
        static Guid SubSleep = new Guid("238c9fa8-0aad-41ed-83f4-97be242c8f20");
        static Guid StandbyIdle = new Guid("29f6c1db-86da-48c5-9fdb-f2b67b1f44da");

        [DllImport("powrprof.dll")]
        static extern uint PowerGetActiveScheme(IntPtr root, out IntPtr scheme);
        [DllImport("powrprof.dll")]
        static extern uint PowerSetActiveScheme(IntPtr root, ref Guid scheme);
        [DllImport("powrprof.dll")]
        static extern uint PowerReadACValueIndex(IntPtr root, ref Guid scheme, ref Guid sub, ref Guid setting, out uint value);
        [DllImport("powrprof.dll")]
        static extern uint PowerReadDCValueIndex(IntPtr root, ref Guid scheme, ref Guid sub, ref Guid setting, out uint value);
        [DllImport("powrprof.dll")]
        static extern uint PowerWriteACValueIndex(IntPtr root, ref Guid scheme, ref Guid sub, ref Guid setting, uint value);
        [DllImport("powrprof.dll")]
        static extern uint PowerWriteDCValueIndex(IntPtr root, ref Guid scheme, ref Guid sub, ref Guid setting, uint value);
        [DllImport("powrprof.dll")]
        static extern uint PowerSettingAccessCheck(int accessor, ref Guid setting);
        [DllImport("powrprof.dll")]
        [return: MarshalAs(UnmanagedType.U1)]
        static extern bool GetPwrCapabilities([Out] byte[] capabilities);
        [DllImport("kernel32.dll")]
        static extern IntPtr LocalFree(IntPtr mem);

        static void Check(uint code)
        {
            if (code != 0) throw new Win32Exception((int)code);
        }

        static Guid ActiveScheme()
        {
            IntPtr p;
            Check(PowerGetActiveScheme(IntPtr.Zero, out p));
            try { return (Guid)Marshal.PtrToStructure(p, typeof(Guid)); }
            finally { LocalFree(p); }
        }

        public static uint Get(Timeout what, Source source)
        {
            Guid scheme = ActiveScheme();
            Guid sub = what == Timeout.ScreenOff ? SubVideo : SubSleep;
            Guid setting = what == Timeout.ScreenOff ? VideoIdle : StandbyIdle;
            uint value;
            Check(source == Source.AC
                ? PowerReadACValueIndex(IntPtr.Zero, ref scheme, ref sub, ref setting, out value)
                : PowerReadDCValueIndex(IntPtr.Zero, ref scheme, ref sub, ref setting, out value));
            return value;
        }

        public static void Set(Timeout what, Source source, uint seconds)
        {
            Guid scheme = ActiveScheme();
            Guid sub = what == Timeout.ScreenOff ? SubVideo : SubSleep;
            Guid setting = what == Timeout.ScreenOff ? VideoIdle : StandbyIdle;
            // 被组策略锁定时写入不会真正生效，提前报错（0 = 接电源，1 = 用电池）
            if (PowerSettingAccessCheck(source == Source.AC ? 0 : 1, ref setting) != 0)
                throw new InvalidOperationException(Lang.T("err_policy"));
            Check(source == Source.AC
                ? PowerWriteACValueIndex(IntPtr.Zero, ref scheme, ref sub, ref setting, seconds)
                : PowerWriteDCValueIndex(IntPtr.Zero, ref scheme, ref sub, ref setting, seconds));
            // 重新激活同一计划，改动才会立即生效
            Check(PowerSetActiveScheme(IntPtr.Zero, ref scheme));
        }

        /// <summary>硬件是否支持睡眠（S1–S3 或现代待机）。很多虚拟机和服务器不支持。</summary>
        public static bool SleepSupported
        {
            get
            {
                // SYSTEM_POWER_CAPABILITIES：偏移 3–5 为 S1–S3，20 为 AoAc（现代待机，Win8 起，更早恒为 0）
                byte[] c = new byte[76];
                if (!GetPwrCapabilities(c)) return true;
                return c[3] != 0 || c[4] != 0 || c[5] != 0 || c[20] != 0;
            }
        }

        public static bool HasBattery
        {
            get
            {
                BatteryChargeStatus s = SystemInformation.PowerStatus.BatteryChargeStatus;
                return s == BatteryChargeStatus.Unknown || (s & BatteryChargeStatus.NoSystemBattery) == 0;
            }
        }

        public static Source CurrentSource
        {
            get
            {
                return SystemInformation.PowerStatus.PowerLineStatus == PowerLineStatus.Offline
                    ? Source.Battery : Source.AC;
            }
        }

        public static string Format(uint seconds)
        {
            if (seconds == 0) return Lang.T("never");
            if (seconds < 60) return Lang.T("seconds", seconds);
            if (seconds % 3600 == 0) return Lang.T(seconds == 3600 ? "hour" : "hours", seconds / 3600);
            return Lang.T("minutes", Math.Round(seconds / 60.0, 1));
        }
    }
}
