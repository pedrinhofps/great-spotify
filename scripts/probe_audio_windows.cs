// Diagnóstico local de Core Audio em processo descartável, Windows x64.
// Os espaços reservados preservam a ordem da vtable, sem expor setters.
using System;
using System.Diagnostics;
using System.IO;
using System.Runtime.InteropServices;
using System.Collections.Generic;

namespace GreatSpotifyProbe {
    [ComImport, Guid("BCDE0395-E52F-467C-8E3D-C4579291692E")]
    class DeviceEnumerator {}

    [ComImport, Guid("A95664D2-9614-4F35-A746-DE8DB63617E6"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    interface IDevices {
        void EnumAudioEndpoints(int flow, uint states, out ICollection devices);
    }
    [ComImport, Guid("0BD7A1BE-7A1A-44DB-8397-CC5392387B5E"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    interface ICollection {
        void GetCount(out uint count);
        void Item(uint index, out IDevice device);
    }
    [ComImport, Guid("D666063F-1587-4E43-81F1-B948E807363F"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    interface IDevice {
        void Activate(ref Guid id, uint context, IntPtr parameters,
                      [MarshalAs(UnmanagedType.IUnknown)] out object manager);
    }
    [ComImport, Guid("77AA99A0-1BD6-484F-8BC7-2C654C9A9B6F"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    interface IAudioSessionManager2 {
        void Skip1();
        void Skip2();
        void GetSessionEnumerator(out ISessions sessions);
    }
    [ComImport, Guid("E2F5BB11-0570-40CA-ACDD-3AA01277DEE8"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    interface ISessions {
        void GetCount(out int count);
        void GetSession(int index, [MarshalAs(UnmanagedType.IUnknown)] out object session);
    }
    [ComImport, Guid("BFB7FF88-7239-4FC9-8FA2-07C950BE9C6D"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    interface IAudioSessionControl2 {
        void GetState(out int state);
        void Skip1(); void Skip2(); void Skip3(); void Skip4(); void Skip5();
        void Skip6(); void Skip7(); void Skip8(); void Skip9(); void Skip10();
        [PreserveSig] int GetProcessId(out uint id);
    }
    [ComImport, Guid("87CE5498-68D6-44E5-9215-6DA47EF883D8"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    interface ISimpleAudioVolume {
        void Skip1();
        void GetMasterVolume(out float level);
        void Skip2();
        void GetMute([MarshalAs(UnmanagedType.Bool)] out bool muted);
    }

    class Reader {
        [MTAThread]
        static int Main() {
            try { return Inspect(); }
            catch (Exception ex) { Console.Error.WriteLine(ex.GetType().Name); return 1; }
        }

        static int Inspect() {
            var processes = new Dictionary<uint,string>();
            var expected = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ApplicationData),
                                        "Spotify", "Spotify.exe");
            int inaccessible = 0;
            foreach (var p in Process.GetProcessesByName("Spotify")) {
                using (p) {
                    try {
                        var path = p.MainModule.FileName;
                        string kind = path.Equals(expected, StringComparison.OrdinalIgnoreCase) ? "desktop" :
                            path.IndexOf(@"\WindowsApps\SpotifyAB.SpotifyMusic_", StringComparison.OrdinalIgnoreCase) >= 0
                            ? "store_candidate" : "unknown";
                        processes.Add((uint)p.Id, kind);
                    } catch (System.ComponentModel.Win32Exception) { inaccessible++; }
                      catch (InvalidOperationException) { inaccessible++; }
                }
            }
            ICollection devices;
            ((IDevices)new DeviceEnumerator()).EnumAudioEndpoints(0, 1, out devices); // render, active
            uint outputs;
            devices.GetCount(out outputs);
            int found = 0, failures = 0;
            for (uint d = 0; d < outputs; d++) {
                try {
                    IDevice device;
                    devices.Item(d, out device);
                    object raw;
                    Guid iid = typeof(IAudioSessionManager2).GUID;
                    device.Activate(ref iid, 23, IntPtr.Zero, out raw);
                    ISessions sessions;
                    ((IAudioSessionManager2)raw).GetSessionEnumerator(out sessions);
                    int count;
                    sessions.GetCount(out count);
                    for (int i = 0; i < count; i++) {
                        object session;
                        sessions.GetSession(i, out session);
                        var control = (IAudioSessionControl2)session;
                        uint id;
                        int hr = control.GetProcessId(out id);
                        Marshal.ThrowExceptionForHR(hr);
                        if (!processes.ContainsKey(id)) continue;
                        found++;
                        int state;
                        control.GetState(out state);
                        Console.Write("candidate={0} single_pid={1} nonexpired={2} ",
                                      processes[id], hr == 0, state != 2);
                        if (hr != 0 || state == 2 || processes[id] == "unknown") {
                            Console.WriteLine("skipped");
                            continue;
                        }
                        float level;
                        bool muted;
                        var volume = (ISimpleAudioVolume)session;
                        volume.GetMasterVolume(out level);
                        volume.GetMute(out muted);
                        Console.WriteLine("level_in_range={0} mute_read=True", level >= 0 && level <= 1);
                    }
                } catch (COMException) { failures++; }
            }
            Console.WriteLine("processes={0} inaccessible={1} outputs={2} matches={3} errors={4}",
                              processes.Count, inaccessible, outputs, found, failures);
            return failures == 0 ? 0 : 2;
        }
    }
}
