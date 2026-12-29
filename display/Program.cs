using System.Diagnostics;
using System.IO.Compression;
using System.Reflection;
using System.Security.Cryptography;
using System.Runtime.InteropServices;

internal static class Display
{
    [StructLayout(LayoutKind.Sequential, CharSet=CharSet.Unicode)]
    struct Info {
        public int size;
        public string id;
        public IntPtr hardware, compatible, container;
        public int flags;
        public string title, location;
        public IntPtr descriptor;
    }
    [DllImport("AireLink.Callback.dll", ExactSpelling=true)]
    [DefaultDllImportSearchPaths(DllImportSearchPath.AssemblyDirectory)]
    static extern int CreationStatus();
    [DllImport("cfgmgr32.dll",CharSet=CharSet.Unicode,ExactSpelling=true)]
    static extern int SwDeviceCreate(string name,string parent,ref Info info,int count,IntPtr props,IntPtr callback,IntPtr context,out IntPtr handle);
    [DllImport("cfgmgr32.dll")]
    static extern void SwDeviceClose(IntPtr handle);

    static int Main(string[] args)
    {
        if(args.Length!=2 || !int.TryParse(args[0],out int pid) || !Guid.TryParse(args[1],out var token))return 2;
        using var parent=Process.GetProcessById(pid);
        using var stop=EventWaitHandle.OpenExisting(@"Local\AireLink-"+token.ToString("N"));
        using var package=Assembly.GetExecutingAssembly().GetManifestResourceStream("vdd.zip");
        if(Convert.ToHexString(SHA256.HashData(package))!="9238068C6288E05445381E7BFB111D71E1A554D44F5F9293D5156D181C83C066")return 3;
        package.Position=0;
        var temp=Directory.CreateTempSubdirectory("AireLink-");
        try {
            ZipFile.ExtractToDirectory(package,temp.FullName);
            using var stage=Process.Start(new ProcessStartInfo(Path.Combine(Environment.SystemDirectory,"pnputil.exe")){
                UseShellExecute=false,CreateNoWindow=true,ArgumentList={"/add-driver", Path.Combine(temp.FullName,"MttVDD.inf")}});
            stage.WaitForExit();
            if(stage.ExitCode!=0)return 4;
        } finally {temp.Delete(true);}
        var info=new Info{size=Marshal.SizeOf<Info>(),id="Screen",hardware=Marshal.StringToHGlobalUni("MttVDD\0\0"),flags=11,title="AireLink"};
        var module = NativeLibrary.Load(Path.Combine(AppContext.BaseDirectory, "AireLink.Callback.dll"));
        var callback = NativeLibrary.GetExport(module, "Created");
        info.compatible=info.hardware;
        var hr=SwDeviceCreate("AireLink",@"HTREE\ROOT\0",ref info,0,IntPtr.Zero,callback,IntPtr.Zero,out var handle);
        if(hr<0)return hr;
        try {
            var started=Stopwatch.StartNew();
            while(CreationStatus()==1) {
                if(parent.HasExited||stop.WaitOne(100)) return 0;
                if(started.ElapsedMilliseconds>20000)return 6;
            }
            if(CreationStatus()<0)return CreationStatus();
            while(!parent.HasExited&&!stop.WaitOne(500)){}
        } finally {SwDeviceClose(handle);Marshal.FreeHGlobal(info.hardware);}
        return 0;
    }
}
