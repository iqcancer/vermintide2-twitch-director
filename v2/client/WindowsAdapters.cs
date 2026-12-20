using System.Diagnostics;
using System.IO.Pipes;
using System.Runtime.InteropServices;
using System.Security.Cryptography.X509Certificates;
using System.Security.Principal;
using System.Text.Json;
using Microsoft.Win32;
using Microsoft.Win32.SafeHandles;

namespace DirectorClient;

internal sealed class UserProxy : IProxy
{
    const string Key=@"Software\Microsoft\Windows\CurrentVersion\Internet Settings";
    const string Value="ProxyOverride";
    static string FileName=>Files.At("proxy.json");
    [DllImport("wininet.dll",SetLastError=true)] static extern bool InternetSetOption(IntPtr h,int option,IntPtr data,int size);
    public bool Enabled {get {using var key=Registry.CurrentUser.OpenSubKey(Key);return key?.GetValue("ProxyEnable") is 1;}}
    public ProxyState? State
    {
        get=>Files.Read<ProxyState>(FileName);
        set{if(value==null) File.Delete(FileName); else Files.Save(FileName,value);}
    }
    public ProxyValue Read()
    {
        using var k=Registry.CurrentUser.OpenSubKey(Key);
        var v=k?.GetValue(Value,null,RegistryValueOptions.DoNotExpandEnvironmentNames);
        if(v==null)return new(false,"");
        var kind=k!.GetValueKind(Value);
        if(kind is not (RegistryValueKind.String or RegistryValueKind.ExpandString)) throw new IOException("不支持此代理设置类型");
        return new(true,(string)v,kind);
    }
    public void Replace(ProxyValue expected,ProxyValue value)
    {
        using var k=Registry.CurrentUser.OpenSubKey(Key,true)??throw new IOException("无法打开用户代理设置");
        if(Read()!=expected) throw new IOException("代理设置已改变");
        if(value.Exists) k.SetValue(Value,value.Text,value.Kind);
        else k.DeleteValue(Value,false);
        k.Flush();
        if(!InternetSetOption(0,39,0,0)|!InternetSetOption(0,37,0,0)) throw new IOException("代理设置已写入，但刷新失败");
    }
}

internal sealed class WindowsMachine : IMachine
{
    const string Journal=@"SOFTWARE\VermintwitchDirectorV2";
    static readonly string HostsPath=Path.Combine(Environment.SystemDirectory,"drivers","etc","hosts");
    [DllImport("crypt32.dll",SetLastError=true)]
    static extern bool CertAddEncodedCertificateToStore(IntPtr store,uint enc,byte[] der,int size,uint disposition,out IntPtr context);
    [DllImport("crypt32.dll")] static extern bool CertFreeCertificateContext(IntPtr context);
    public MachineState? State
    {
        get{
            using var k=Registry.LocalMachine.OpenSubKey(Journal);
            return k?.GetValue("Transaction") is byte[] raw ?
                JsonSerializer.Deserialize<MachineState>(raw)??throw new IOException("事务日志损坏"):null;
        }
        set{
            using var k=Registry.LocalMachine.CreateSubKey(Journal,true);
            if(value==null) k.DeleteValue("Transaction",false);
            else k.SetValue("Transaction",JsonSerializer.SerializeToUtf8Bytes(value),RegistryValueKind.Binary);
            k.Flush();
        }
    }
    public byte[] Hosts()
    {
        for(string? p=HostsPath;p!=null;p=Path.GetDirectoryName(p))
            if(File.GetAttributes(p).HasFlag(FileAttributes.ReparsePoint)) throw new IOException("拒绝重解析路径");
        return File.ReadAllBytes(HostsPath);
    }
    public void Replace(byte[] expected,byte[] data)
    {
        var temp=HostsPath+"."+Guid.NewGuid().ToString("N");
        try
        {
            using(var f=new FileStream(temp,FileMode.CreateNew,FileAccess.Write,FileShare.None))
            {
                f.Write(data);
                f.Flush(true);
            }
            if(!Hosts().SequenceEqual(expected)) throw new IOException("hosts 已被外部更改");
            File.Replace(temp,HostsPath,null);
        }
        finally{File.Delete(temp);}
    }
    public RootStatus Check(string pin)
    {
        using var store=new X509Store(StoreName.Root,StoreLocation.LocalMachine);
        store.Open(OpenFlags.ReadOnly|OpenFlags.OpenExistingOnly);
        bool conflict=false;
        foreach(var c in store.Certificates)
        {
            using(c)
            {
                if(Trust.Pin(c.RawData)==pin)return RootStatus.Present;
                if(c.GetNameInfo(X509NameType.SimpleName,false)=="VermintwitchDirector Root CA")conflict=true;
            }
        }
        return conflict?RootStatus.Conflict:RootStatus.Absent;
    }
    public void Add(byte[] der,string id)
    {
        using var store=new X509Store(StoreName.Root,StoreLocation.LocalMachine);
        store.Open(OpenFlags.ReadWrite|OpenFlags.OpenExistingOnly);
        if(Check(Trust.Pin(der))!=RootStatus.Absent||
           !CertAddEncodedCertificateToStore(store.StoreHandle,1,der,der.Length,1,out var ctx))
            throw new IOException("无法以新增方式签入证书，未覆盖任何证书");
        try{
            using var cert=new X509Certificate2(ctx);
            cert.FriendlyName="VTD2-"+id;
        }finally{CertFreeCertificateContext(ctx);}
    }
    public void RemoveOwned(string pin,string id)
    {
        using var store=new X509Store(StoreName.Root,StoreLocation.LocalMachine);
        store.Open(OpenFlags.ReadWrite|OpenFlags.OpenExistingOnly);
        foreach(var cert in store.Certificates)
        {
            using(cert)
            {
                if(Trust.Pin(cert.RawData)!=pin)continue;
                if(cert.FriendlyName!="VTD2-"+id)throw new IOException("根证书归属已变化，保留原证书");
                store.Remove(cert);
                if(Check(pin)==RootStatus.Present) throw new IOException("证书移除未生效");
                return;
            }
        }
    }
    public void Flush()
    {
        using var p=Process.Start(new ProcessStartInfo(Path.Combine(Environment.SystemDirectory,"ipconfig.exe"),"/flushdns")
            {UseShellExecute=false,CreateNoWindow=true,WindowStyle=ProcessWindowStyle.Hidden});
        if(p==null||!p.WaitForExit(6000)||p.ExitCode!=0) throw new IOException("DNS 刷新失败");
    }
}

internal sealed class Broker : IDisposable
{
    [DllImport("kernel32.dll")] static extern bool GetNamedPipeServerProcessId(SafePipeHandle pipe,out int id);
    [DllImport("kernel32.dll")] static extern bool GetNamedPipeClientProcessId(SafePipeHandle pipe,out int id);
    readonly string nonce=Guid.NewGuid().ToString("N");
    NamedPipeServerStream? pipe;
    StreamReader? reader;
    StreamWriter? writer;
    Process? child;
    public async Task Open()
    {
        var acl=new PipeSecurity();
        acl.SetAccessRuleProtection(true,false);
        foreach(var sid in new[]{WindowsIdentity.GetCurrent().User!,new SecurityIdentifier(WellKnownSidType.BuiltinAdministratorsSid,null)})
            acl.AddAccessRule(new PipeAccessRule(sid,PipeAccessRights.FullControl,System.Security.AccessControl.AccessControlType.Allow));
        pipe=NamedPipeServerStreamAcl.Create("VTD-"+nonce,PipeDirection.InOut,1,PipeTransmissionMode.Byte,PipeOptions.Asynchronous,8192,8192,acl);
        child=Process.Start(new ProcessStartInfo(Environment.ProcessPath!,$"--broker {nonce} {Environment.ProcessId}"){UseShellExecute=true,Verb="runas"})
            ??throw new IOException("未获得管理员授权");
        using var timeout=new CancellationTokenSource(20000);
        await pipe.WaitForConnectionAsync(timeout.Token);
        if(!GetNamedPipeClientProcessId(pipe.SafePipeHandle,out int peer)||peer!=child.Id)
            throw new IOException("助手身份无效");
        reader=new(pipe);
        writer=new(pipe){AutoFlush=true};
    }
    public async Task Send(Plan? plan)
    {
        await writer!.WriteLineAsync(JsonSerializer.Serialize(plan));
        string? reply=await reader!.ReadLineAsync();
        if(reply!="OK") throw new IOException(reply??"权限助手已离线，请重新恢复");
    }
    public void Dispose()
    {
        pipe?.Dispose();
        child?.Dispose();
    }
    public static int Run(string nonce,int parent)
    {
        if(!Guid.TryParseExact(nonce,"N",out _)||!new WindowsPrincipal(WindowsIdentity.GetCurrent()).IsInRole(WindowsBuiltInRole.Administrator))return 2;
        using var pipe=new NamedPipeClientStream(".","VTD-"+nonce,PipeDirection.InOut,PipeOptions.None,TokenImpersonationLevel.Identification);
        pipe.Connect(10000);
        using var caller=Process.GetProcessById(parent);
        if(!GetNamedPipeServerProcessId(pipe.SafePipeHandle,out var pid)||pid!=parent||
           caller.SessionId!=Process.GetCurrentProcess().SessionId||
           !string.Equals(caller.MainModule?.FileName,Environment.ProcessPath,StringComparison.OrdinalIgnoreCase))return 3;
        using var reader=new StreamReader(pipe);
        using var writer=new StreamWriter(pipe){AutoFlush=true};
        using var mutex=new Mutex(true,@"Global\VermintwitchDirectorMachineV2",out var owned);
        if(!owned){writer.WriteLine("已有助手正在使用此机器");return 4;}
        var io=new WindowsMachine();
        var tx=new MachineLease(io);
        bool active=false;
        try
        {
            while(reader.ReadLine() is {} line)
            {
                try
                {
                    if(line.Length>32000)throw new InvalidDataException();
                    var p=JsonSerializer.Deserialize<Plan>(line);
                    if(p==null)
                    {
                        tx.Restore();
                        active=false;
                        writer.WriteLine("OK");
                        return 0;
                    }
                    if(active||io.State!=null)throw new IOException("已有未恢复事务");
                    Trust.Verify(p.Der,p.Pin);
                    if(!Trust.Lan(p.Ip))throw new IOException("非专用网络地址");
                    var root=io.Check(p.Pin);
                    if(root==RootStatus.Conflict)throw new IOException("同主题异指纹证书冲突");
                    if(root==RootStatus.Absent && MessageBox.Show(
                        $"请与导演机核对完整 SHA-256\n{p.Pin}\n\n将为整台计算机信任该根证书，并将两个 Twitch 域名指向 {p.Ip}。\n"+
                        (p.Keep?"退出时保留此根。":"退出时卸载本次新增根。")+"\n仅在确认服务器可信时继续。",
                        "确认签入导演证书",MessageBoxButtons.YesNo,MessageBoxIcon.Warning,MessageBoxDefaultButton.Button2)!=DialogResult.Yes)
                        throw new IOException("未批准签入");
                    active=true;
                    tx.Apply(p);
                    writer.WriteLine("OK");
                }
                catch(Exception ex){writer.WriteLine(ex.Message.ReplaceLineEndings(" "));}
            }
        }
        finally
        {
            if(active)tx.Restore();
        }
        return 0;
    }
}
