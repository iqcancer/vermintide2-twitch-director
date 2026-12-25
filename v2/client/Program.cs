using System.Diagnostics;
using Microsoft.Win32;

namespace DirectorClient;

internal static class Program
{
    [STAThread]
    static int Main(string[] args)
    {
        ApplicationConfiguration.Initialize();
        try
        {
            if(args is ["--self-test",var file])
                return Checks.Run(file,null);
            if(args is ["--interop",var path,var port,var pin,var code])
                return Checks.Run(path,()=>Checks.Interop(int.Parse(port),pin,code));
            if(args is ["--broker",var nonce,var id])
                return Broker.Run(nonce,int.Parse(id));
            if(args.Length!=0)return 2;
            using var mutex=new Mutex(true,@"Local\VermintwitchDirectorUserV2",out bool owned);
            if(!owned){MessageBox.Show("导演客户端已在运行，请切换到原窗口。");return 1;}
            Application.Run(new MainForm(Settings.Load()));
            return 0;
        }
        catch(Exception e)
        {
            if(args.Length==0)MessageBox.Show(e.Message,"导演客户端");
            return 1;
        }
    }
}

internal sealed class MainForm:Form
{
    Settings settings;
    readonly TextBox ip=new(){Width=182,PlaceholderText="导演机 IPv4"},pin=new(){Width=510,PlaceholderText="导演机显示的 SHA-256 指纹"},
        code=new(){Width=156,PlaceholderText="首次配对码",MaxLength=8};
    readonly NumericUpDown port=new(){Width=96,Minimum=1,Maximum=65535};
    readonly CheckBox keep=new(){AutoSize=true,Text="退出时保留本次新装的根证书"};
    readonly ComboBox monitor=new(){DropDownStyle=ComboBoxStyle.DropDownList,Width=354};
    readonly Button start=Btn("连接并启动"), stop=Btn("还原并断开"), edit=Btn("调整框位置"),recover=Btn("检查 / 恢复残留");
    readonly Label status=new(){AutoSize=false,Width=545,Height=102,AutoEllipsis=true,ForeColor=Color.FromArgb(255,209,132)};
    readonly UserProxy proxy=new();
    readonly WindowsMachine machine=new();
    Broker? broker;
    Link? link;
    CancellationTokenSource life=new();
    Task? pump;
    bool busy,closing,allowClose,editing,stale;
    int revision;
    readonly SemaphoreSlim gate=new(1,1);
    static Button Btn(string name)=>new(){Text=name,AutoSize=true,Padding=new Padding(5),BackColor=Color.FromArgb(86,65,157),FlatStyle=FlatStyle.Flat,ForeColor=Color.White};
    static Label LabelOf(string t)=>new(){Text=t,AutoSize=true,Padding=new Padding(0,5,2,4)};
    static string KeyOf(Screen s)=>s.DeviceName+" "+s.Bounds.Width+"×"+s.Bounds.Height;
    static FlowLayoutPanel Row(params Control[] cs)
    {
        var row=new FlowLayoutPanel{AutoSize=true,WrapContents=false,Margin=new Padding(0,4,0,4)};
        row.Controls.AddRange(cs);
        return row;
    }
    public MainForm(Settings s,bool test=false)
    {
        settings=s;
        Text="鼠疫 2  ·  Director Client";
        StartPosition=FormStartPosition.CenterScreen;
        BackColor=Color.FromArgb(22,26,40);ForeColor=Color.White;
        Font=new Font("Microsoft YaHei UI",10);
        AutoSize=true;AutoSizeMode=AutoSizeMode.GrowAndShrink;
        FormBorderStyle=FormBorderStyle.FixedSingle;MaximizeBox=false;
        var wrap=new FlowLayoutPanel{FlowDirection=FlowDirection.TopDown,Padding=new Padding(22),AutoSize=true,WrapContents=false};
        var title=LabelOf("TWITCH    /    游戏机助手");
        title.Font=new Font(Font.FontFamily,17,FontStyle.Bold);
        title.ForeColor=Color.FromArgb(194,173,255);
        wrap.Controls.AddRange([title,Row(ip,port,code),LabelOf("证书指纹  ·  首次连接请与导演机逐位核对"),pin,keep,
            Row(monitor,edit),Row(start,stop,recover),status,
            LabelOf("使用无边框窗口化。只在游戏全屏置前时采集。"),
            LabelOf("Clash / Mihomo TUN 请排除 api.twitch.tv 和 irc.chat.twitch.tv。"),
            LabelOf("点 × 自动还原。若异常中断，下次启动请先恢复。")]);
        Controls.Add(wrap);
        ip.Text=s.Ip;pin.Text=s.Pin;port.Value=s.Port;keep.Checked=s.Keep;
        Screens();
        if(test)return;
        start.Click+=async(_,_)=>await Work(Connect);
        stop.Click+=async(_,_)=>await Work(Restore);
        recover.Click+=async(_,_)=>await Work(Restore);
        edit.Click+=async(_,_)=>await Work(Calibrate);
        SystemEvents.DisplaySettingsChanged+=Changed;
        FormClosed+=(_,_)=>SystemEvents.DisplaySettingsChanged-=Changed;
        Shown+=async(_,_)=>await Work(async()=>{
            if(machine.State!=null||proxy.State!=null){await Restore();return;}
            if(settings.Token.Length>0)await Connect();
            else status.Text="在导演机打开管理页，输入显示的地址、指纹及配对码。";
        });
        FormClosing+=async(_,e)=>{
            if(allowClose)return;
            e.Cancel=true;
            if(closing)return;
            closing=true;
            life.Cancel();
            await Task.Yield();
            while(busy)await Task.Delay(50);
            try{await Restore();allowClose=true;}
            catch(Exception ex)
            {
                allowClose=MessageBox.Show(ex.Message+"\n保留恢复记录并退出？下次启动可重试。","未完全还原",MessageBoxButtons.YesNo,
                    MessageBoxIcon.Warning,MessageBoxDefaultButton.Button2)==DialogResult.Yes;
            }
            if(allowClose)Close();else {closing=false;Enable();}
        };
    }
    void Screens()
    {
        monitor.Items.Clear();
        monitor.Items.AddRange(Screen.AllScreens.Select(KeyOf).Cast<object>().ToArray());
        monitor.SelectedItem=settings.ScreenId;
        if(monitor.SelectedIndex<0&&settings.ScreenId=="")monitor.SelectedItem=KeyOf(Screen.PrimaryScreen!);
    }
    Screen Selected()=>Screen.AllScreens.FirstOrDefault(x=>KeyOf(x)==monitor.Text)??throw new IOException("请选择有效显示器");
    Box[] Boxes(string key)=>settings.Layouts.TryGetValue(key,out var a)&&Box.ValidLayout(a)?a:Box.Defaults();
    void Changed(object? sender,EventArgs e)
    {
        if(IsHandleCreated)BeginInvoke(()=>{stale=true;Screens();status.Text="显示配置已变化，暂停采集。请重新选择显示器并调整框。";Enable();});
    }
    void Enable()
    {
        bool ready=!busy&&!closing;
        ip.Enabled=port.Enabled=code.Enabled=pin.Enabled=keep.Enabled=start.Enabled=ready&&link==null;
        stop.Enabled=ready&&link!=null;
        recover.Enabled=ready&&link==null;
        monitor.Enabled=ready&&(link==null||stale);
        edit.Enabled=ready;
    }
    async Task Work(Func<Task> action)
    {
        if(busy||closing)return;
        busy=true;Enable();
        try{await action();}
        catch(Exception e){status.Text=e.GetBaseException().Message;}
        finally{busy=false;Enable();}
    }
    async Task OpenBroker()
    {
        broker=new Broker();
        try{await broker.Open();}catch{broker.Dispose();broker=null;throw;}
    }
    async Task Connect()
    {
        if(machine.State!=null||proxy.State!=null)throw new IOException("检测到未结事务，请先点击恢复");
        var screen=Selected();
        string fingerprint=pin.Text.Replace(" ","").Replace(":","").Trim().ToUpperInvariant();
        string address=ip.Text.Trim();
        if(settings.Pin!=""&&settings.Pin!=fingerprint&&MessageBox.Show("服务器指纹改变，请确认已核对新指纹。继续重新配对？","身份变化",
            MessageBoxButtons.YesNo,MessageBoxIcon.Warning,MessageBoxDefaultButton.Button2)!=DialogResult.Yes)return;
        if(machine.Check(fingerprint)==RootStatus.Conflict)throw new IOException("已有同名异指纹根证书，已中止。请先核对导演机身份。");
        life.Dispose();life=new();
        var ct=life.Token;
        status.Text="正在验证证书和配对…";
        try
        {
            link=new Link(address,(int)port.Value,fingerprint);
            var cert=await link.Certificate(ct);
            string token=await link.Login(code.Text.Trim(),settings.Pin==fingerprint&&code.Text==""?settings.Open():"",ct);
            settings=settings with{Ip=address,Pin=fingerprint,Port=(int)port.Value,Token=Settings.Seal(token),Keep=keep.Checked,ScreenId=KeyOf(screen)};
            settings.Save();code.Clear();
            status.Text="等待 Windows 授权。将临时修改两条域名映射及系统代理例外。";
            ct.ThrowIfCancellationRequested();
            await OpenBroker();
            await broker!.Send(new Plan(address,fingerprint,cert,keep.Checked));
            ct.ThrowIfCancellationRequested();
            new ProxyLease(proxy).Apply();
            using var probe=CancellationTokenSource.CreateLinkedTokenSource(ct);
            probe.CancelAfter(10000);
            await link.Probe(probe.Token);
            status.Text=link.State;
            stale=false;
            pump=Pump(ct);
        }
        catch(Exception e)
        {
            var message=e.GetBaseException().Message;
            await Restore();
            throw new IOException("连接未完成 · "+message);
        }
    }
    async Task Restore()
    {
        life.Cancel();
        status.Text="正在还原…";
        var errors=new List<string>();
        if(pump!=null){try{await pump;}catch(OperationCanceledException){}pump=null;}
        if(link!=null&&broker!=null)
        {
            using var cancel=new CancellationTokenSource(900);
            try{await link.Send(null,revision,cancel.Token);}catch{/* Offline exit must still roll back. */}
        }
        link?.Dispose();link=null;
        try{new ProxyLease(proxy).Restore();}
        catch(Exception e)
        {
            try
            {
                var t=proxy.State;
                if(t!=null&&MessageBox.Show(e.Message+"\n原值  "+t.Before.Text+"\n本应用写入  "+t.After.Text+
                    "\n当前  "+proxy.Read().Text+"\n是否保留当前值并结束代理恢复？","代理冲突",MessageBoxButtons.YesNo,MessageBoxIcon.Warning,
                    MessageBoxDefaultButton.Button2)==DialogResult.Yes)proxy.State=null;
                else errors.Add(e.Message);
            }
            catch(Exception readError){errors.Add(readError.Message);}
        }
        try
        {
            if(broker==null&&machine.State!=null)await OpenBroker();
            if(broker!=null)await broker.Send(null);
        }
        catch(Exception e){errors.Add(e.Message);}
        finally{broker?.Dispose();broker=null;}
        if(errors.Count>0)throw new IOException(string.Join("\n",errors));
        status.Text="已断开，系统配置已按快照及证书选项处理。";
    }
    async Task Calibrate()
    {
        var screen=Selected();
        var key=KeyOf(screen);
        editing=true;
        await gate.WaitAsync();
        try
        {
            if(link!=null)try{await link.Send(null,revision,life.Token);}catch{}
            using var overlay=new Overlay(screen.Bounds,Boxes(key));
            if(overlay.ShowDialog(this)==DialogResult.OK)
            {
                var updated=settings with{ScreenId=key,Layouts=new(settings.Layouts){[key]=overlay.Result}};
                updated.Save();settings=updated;revision++;stale=false;
                status.Text=$"已保存并应用 {updated.Layouts[key].Length-1} 人布局。";
            }
            await Task.Delay(250);
        }
        finally{editing=false;gate.Release();}
    }
    internal static string Summary(Bar[] bars)
    {
        string Detail(int i)=>$"P{i+1} {bars[i].ratio:P0}";
        if(bars.Length<=4)return "采集中 · "+string.Join("  ",Enumerable.Range(0,bars.Length).Select(Detail));
        int danger=bars.Count(b=>b.down||b.ratio<.35);
        var details=Enumerable.Range(0,Math.Min(4,bars.Length-1)).Select(Detail);
        return $"采集中（{bars.Length}人） · 均血 {bars.Average(b=>b.ratio):P0} · 危 {danger}\n"+
            string.Join("  ",details)+(bars.Length>5?"  …  ":"  ")+Detail(bars.Length-1);
    }
    async Task Pump(CancellationToken ct)
    {
        var sampler=new Sampler();
        int delay=1200,version=-1;
        long pausedAt=-10000;
        while(!ct.IsCancellationRequested)
        {
            await gate.WaitAsync(ct);
            try
            {
                if(editing){await Task.Delay(50,ct);continue;}
                if(version!=revision){sampler=new Sampler();version=revision;}
                var key=settings.ScreenId;
                var screen=Screen.AllScreens.FirstOrDefault(s=>KeyOf(s)==key);
                var boxes=Boxes(key);
                Frame? frame=stale||screen==null?null:await Task.Run(()=>sampler.Read(screen.Bounds,boxes),ct);
                if(stale)frame=null;
                if(frame!=null||Environment.TickCount64-pausedAt>=4000)
                {
                    await link!.Send(frame,revision,ct);
                    pausedAt=frame==null?Environment.TickCount64:-10000;
                }
                status.Text=link!.State+"\n"+(stale?"显示配置变化，请重新校准":frame==null?"等待游戏无边框全屏置前，已暂停采集":Summary(frame.Bars));
                delay=1200;
            }
            catch(OperationCanceledException)when(ct.IsCancellationRequested){break;}
            catch(Exception ex){delay=Math.Min(15000,delay*2);status.Text="暂停，正在重试 · "+ex.GetBaseException().Message;}
            finally{gate.Release();}
            await Task.Delay(delay,ct);
        }
    }
}
