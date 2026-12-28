using System;
using System.Collections.Generic;
using System.Runtime.InteropServices;

namespace ScreenSleepTray
{
    /// <summary>CPU、内存、显卡的使用率。CPU 和显卡是两次 Update 之间的平均值，因此至少要调用两次。</summary>
    sealed class SystemUsage : IDisposable
    {
        /// <summary>百分比；null 表示暂无数据或本机不支持。</summary>
        public double? Cpu, Ram, Gpu;
        public ulong RamUsed, RamTotal;

        long lastIdle, lastTotal;
        IntPtr query, gpuCounter;
        bool gpuOpened;

        [StructLayout(LayoutKind.Sequential)]
        struct MemoryStatus
        {
            public uint Length, Load;
            public ulong TotalPhys, AvailPhys, TotalPage, AvailPage, TotalVirtual, AvailVirtual, AvailExtended;
        }

        [DllImport("kernel32.dll")]
        static extern bool GetSystemTimes(out long idle, out long kernel, out long user);
        [DllImport("kernel32.dll")]
        static extern bool GlobalMemoryStatusEx(ref MemoryStatus status);
        [DllImport("pdh.dll", CharSet = CharSet.Unicode)]
        static extern uint PdhOpenQueryW(string source, IntPtr userData, out IntPtr query);
        [DllImport("pdh.dll", CharSet = CharSet.Unicode)]
        static extern uint PdhAddEnglishCounterW(IntPtr query, string path, IntPtr userData, out IntPtr counter);
        [DllImport("pdh.dll")]
        static extern uint PdhCollectQueryData(IntPtr query);
        [DllImport("pdh.dll", CharSet = CharSet.Unicode)]
        static extern uint PdhGetFormattedCounterArrayW(IntPtr counter, uint format, ref uint size, out uint count, IntPtr items);
        [DllImport("pdh.dll")]
        static extern uint PdhCloseQuery(IntPtr query);

        const uint PdhDouble = 0x200, PdhMoreData = 0x800007D2;

        void OpenGpu()
        {
            gpuOpened = true;
            // 显卡计数器从 Windows 10 1709 开始提供；用英文名添加，与系统语言无关
            if (PdhOpenQueryW(null, IntPtr.Zero, out query) != 0) { query = IntPtr.Zero; return; }
            if (PdhAddEnglishCounterW(query, @"\GPU Engine(*)\Utilization Percentage", IntPtr.Zero, out gpuCounter) != 0)
                gpuCounter = IntPtr.Zero;
        }

        /// <param name="gpu">读取显卡开销最大，传 false 时保留上次的值。</param>
        public void Update(bool gpu = true)
        {
            long idle, kernel, user;
            if (GetSystemTimes(out idle, out kernel, out user))
            {
                long total = kernel + user;            // kernel 已包含 idle
                if (lastTotal != 0 && total > lastTotal)
                    Cpu = Clamp(100.0 * (1 - (double)(idle - lastIdle) / (total - lastTotal)));
                lastIdle = idle;
                lastTotal = total;
            }

            MemoryStatus m = new MemoryStatus();
            m.Length = (uint)Marshal.SizeOf(typeof(MemoryStatus));
            if (GlobalMemoryStatusEx(ref m))
            {
                RamTotal = m.TotalPhys;
                RamUsed = m.TotalPhys - m.AvailPhys;
                Ram = 100.0 * RamUsed / RamTotal;
            }

            if (!gpu) return;
            if (!gpuOpened) OpenGpu();
            Gpu = gpuCounter != IntPtr.Zero && PdhCollectQueryData(query) == 0 ? ReadGpu() : null;
        }

        /// <summary>与任务管理器的算法相同：每个引擎累加所有进程，再取最忙的引擎。</summary>
        double? ReadGpu()
        {
            uint size = 0, count;
            if (PdhGetFormattedCounterArrayW(gpuCounter, PdhDouble, ref size, out count, IntPtr.Zero) != PdhMoreData) return null;
            IntPtr buffer = Marshal.AllocHGlobal((int)size);
            try
            {
                if (PdhGetFormattedCounterArrayW(gpuCounter, PdhDouble, ref size, out count, buffer) != 0) return null;
                Dictionary<string, double> engines = new Dictionary<string, double>();
                double max = 0;
                for (int i = 0; i < count; i++)
                {
                    // PDH_FMT_COUNTERVALUE_ITEM：名称指针在 0，状态在 8，double 在 16，共 24 字节（32 / 64 位相同）
                    IntPtr item = new IntPtr(buffer.ToInt64() + i * 24);
                    if (Marshal.ReadInt32(item, 8) > 1) continue;     // 0 和 1 为有效数据
                    string name = Marshal.PtrToStringUni(Marshal.ReadIntPtr(item));
                    int luid = name.IndexOf("luid_");                 // pid_123_luid_…_phys_0_eng_3_engtype_3D
                    string engine = luid < 0 ? name : name.Substring(luid);
                    double sum;
                    engines.TryGetValue(engine, out sum);
                    sum += BitConverter.Int64BitsToDouble(Marshal.ReadInt64(item, 16));
                    engines[engine] = sum;
                    max = Math.Max(max, sum);
                }
                return Clamp(max);
            }
            finally { Marshal.FreeHGlobal(buffer); }
        }

        static double Clamp(double v) { return Math.Max(0, Math.Min(100, v)); }

        public void Dispose()
        {
            if (query != IntPtr.Zero) PdhCloseQuery(query);
            query = gpuCounter = IntPtr.Zero;
        }
    }
}
