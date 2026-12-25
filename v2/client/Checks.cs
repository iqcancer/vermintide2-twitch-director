using System.Text;
using System.Text.Json;
using System.Security.Cryptography;
using System.Security.Cryptography.X509Certificates;
using Microsoft.Win32;

namespace DirectorClient;

internal static class Checks
{
    sealed class FakeProxy(ProxyValue initial):IProxy
    {
        public bool Enabled{get;set;}=true;
        public ProxyState? State {get;set;}
        public ProxyValue Current=initial;
        public ProxyValue Read()=>Current;
        public void Replace(ProxyValue before,ProxyValue after){if(before!=Current)throw new IOException();Current=after;}
    }
    sealed class FakeMachine:IMachine
    {
        public MachineState? State {get;set;}
        public byte[] Data=Encoding.UTF8.GetBytes("# 测试 hosts\r\n127.0.0.1 localhost");
        public RootStatus Root=RootStatus.Absent;
        public string Owner="";
        public bool Fail;
        public int Flushes,Adds,Removes;
        public byte[] Hosts()=>Data;
        public void Replace(byte[] old,byte[] data){if(!Data.SequenceEqual(old))throw new IOException();Data=data;if(Fail)throw new IOException();}
        public RootStatus Check(string pin)=>Root;
        public void Add(byte[] der,string id){Root=RootStatus.Present;Owner=id;Adds++;}
        public void RemoveOwned(string pin,string id){if(Owner!=id)throw new IOException();Root=RootStatus.Absent;Removes++;}
        public void Flush()=>Flushes++;
    }
    static int count;
    static void Check(bool ok,string name){if(!ok)throw new Exception(name);count++;}
    static void Reject(Action fn,string name)
    {
        try{fn();}catch(IOException){count++;return;}catch(InvalidDataException){count++;return;}
        throw new Exception(name);
    }
    static byte[] MockCert()
    {
        using var key=RSA.Create(2048);
        var request=new CertificateRequest("CN=VermintwitchDirector Root CA",key,HashAlgorithmName.SHA256,RSASignaturePadding.Pkcs1);
        var san=new SubjectAlternativeNameBuilder();
        san.AddDnsName("api.twitch.tv");
        request.CertificateExtensions.Add(san.Build());
        request.CertificateExtensions.Add(new X509BasicConstraintsExtension(true,true,0,true));
        request.CertificateExtensions.Add(new X509KeyUsageExtension(X509KeyUsageFlags.DigitalSignature|X509KeyUsageFlags.KeyCertSign|X509KeyUsageFlags.KeyEncipherment,true));
        request.CertificateExtensions.Add(new X509EnhancedKeyUsageExtension(new OidCollection{new Oid("1.3.6.1.5.5.7.3.1")},false));
        using var c=request.CreateSelfSigned(DateTimeOffset.UtcNow.AddDays(-1),DateTimeOffset.UtcNow.AddDays(1));
        return c.RawData;
    }
    static void TestBars()
    {
        // Mimic an outlined mod label without relying on the installed Windows fonts.
        static void Label(Graphics g,int width,string text)
        {
            int x=(width-text.Length*8)/2;
            foreach(char ch in text)
            {
                string[] glyph=ch switch {
                    '1'=>["010","110","010","010","111"],
                    '3'=>["111","001","111","001","111"],
                    '/'=>["001","001","010","100","100"],
                    _=>["111","101","101","101","111"]
                };
                for(int pass=0;pass<2;pass++)
                for(int y=0;y<5;y++)
                for(int col=0;col<3;col++)
                    if(glyph[y][col]=='1')
                    {
                        int edge=1-pass;
                        g.FillRectangle(pass==0?Brushes.Black:Brushes.White,
                            x+2*col-edge,5+2*y-edge,2+2*edge,2+2*edge);
                    }
                x+=8;
            }
        }
        using var img=new Bitmap(100,20);
        using(var g=Graphics.FromImage(img))
        {
            g.Clear(Color.Lime);
            Label(g,img.Width,"100/100");
        }
        Check(Sampler.Measure(img) is {ratio:1,down:false},"full green beneath 100/100");
        using(var g=Graphics.FromImage(img))
        {
            g.Clear(Color.Black);
            g.FillRectangle(Brushes.Lime,0,1,30,18);
            Label(g,img.Width,"30/100");
        }
        Check(Sampler.Measure(img) is {ratio:.30,down:false},"30/100 digits on empty track");
        using(var g=Graphics.FromImage(img))
        {
            g.Clear(Color.Black);
            g.FillRectangle(Brushes.Lime,0,0,30,20);
            g.FillRectangle(Brushes.White,30,1,40,18);
        }
        Check(Sampler.Measure(img) is {ratio:.70,down:false},"real and temporary HP");
        using(var g=Graphics.FromImage(img))
        {
            g.Clear(Color.Lime);
            g.FillRectangle(Brushes.Red,0,0,30,7);
        }
        Check(Sampler.Measure(img).down,"35% red height across 30% of columns");
        using var narrow=new Bitmap(40,20);
        using(var g=Graphics.FromImage(narrow))
        {
            g.Clear(Color.Black);
            g.FillRectangle(Brushes.Lime,0,0,10,5);
            g.FillRectangle(Brushes.White,10,0,10,13);
            g.FillRectangle(Brushes.White,20,0,10,12);
            g.FillRectangle(Brushes.Red,30,0,10,7);
        }
        Check(Sampler.Measure(narrow) is {ratio:.5,down:false},"inclusive color thresholds and strict red share");
    }
    static void Test()
    {
        TestBars();
        byte[] der=MockCert();
        var plan=new Plan("192.168.1.3",Trust.Pin(der),der,false);
        Reject(()=>Trust.Verify(der,"00"),"pin");
        var forged=der.ToArray();forged[^1]^=1;
        Reject(()=>Trust.Verify(forged,Trust.Pin(forged)),"signature");
        foreach(var root in Enum.GetValues<RootStatus>())
        foreach(bool keep in new[]{true,false})
        {
            var io=new FakeMachine{Root=root};
            var before=io.Data;
            var tx=new MachineLease(io);
            if(root==RootStatus.Conflict){Reject(()=>tx.Apply(plan),"conflict");Check(io.State==null,"no write");continue;}
            tx.Apply(plan with{Keep=keep});
            Check(io.Adds==(root==RootStatus.Absent?1:0),"skip");
            Check(Encoding.UTF8.GetString(io.Data).Contains("irc.chat.twitch.tv"),"hosts");
            new MachineLease(io).Restore();tx.Restore();
            Check(io.Removes==(root==RootStatus.Absent&&!keep?1:0),"ownership");
            Check(io.Data.SequenceEqual(before)&&io.Flushes==2&&io.State==null,"restore");
        }
        var crash=new FakeMachine{Fail=true};
        var old=crash.Data;
        Reject(()=>new MachineLease(crash).Apply(plan),"injected");
        crash.Fail=false;
        new MachineLease(crash).Restore();
        Check(old.SequenceEqual(crash.Data)&&crash.Root==RootStatus.Absent,"crash recovery");
        var edited=new FakeMachine();
        var lease=new MachineLease(edited);
        lease.Apply(plan);
        edited.Data=edited.Data.Concat("10.1.1.1 other\n"u8.ToArray()).ToArray();
        lease.Restore();
        Check(Encoding.UTF8.GetString(edited.Data).EndsWith("localhost\r\n10.1.1.1 other\n"),"preserve additions");
        var conflict=new FakeMachine{Data="127.0.0.5 a api.twitch.tv\n"u8.ToArray()};
        Reject(()=>new MachineLease(conflict).Apply(plan),"existing mapping");
        var original="192.168.1.3 api.twitch.tv # VermintwitchDirector\r\n"u8.ToArray();
        var v1=new FakeMachine{Data=original,Root=RootStatus.Present};
        new MachineLease(v1).Apply(plan);
        new MachineLease(v1).Restore();
        Check(v1.Data.SequenceEqual(original)&&v1.Removes==0,"retain legacy");
        var unknown=new FakeMachine();
        new MachineLease(unknown).Apply(plan);
        unknown.Owner="other";
        Reject(()=>new MachineLease(unknown).Restore(),"unknown owner");
        Check(unknown.Removes==0,"retain");
        foreach(var value in new ProxyValue[]{new(false,""),new(true,""),new(true,"abc;<local>;API.TWITCH.TV",RegistryValueKind.ExpandString)})
        {
            var io=new FakeProxy(value);
            var proxy=new ProxyLease(io);
            proxy.Apply();
            Check(io.Current.Text.EndsWith("irc.chat.twitch.tv;<local>"),"local last");
            new ProxyLease(io).Restore();
            Check(io.Current==value&&io.State==null,"exact proxy");
        }
        var concurrent=new FakeProxy(new(false,""));
        var pl=new ProxyLease(concurrent);
        pl.Apply();concurrent.Current=new(true,"user");
        Reject(pl.Restore,"external proxy");
        Check(concurrent.Current.Text=="user"&&concurrent.State!=null,"keep journal");
        var s=new Rectangle(-1920,100,1920,1080);
        foreach(var box in Box.Defaults())
        {
            var r=box.Pixels(s);
            Check(Box.From(r,s).Pixels(s)==r,"roundtrip");
        }
        var rect=new Rectangle(60,50,300,100);
        Check(Overlay.Adjust(rect,16,1,0,s.Size,true).Left==61,"nudge");
        Check(Overlay.Adjust(rect,5,1000,1000,s.Size,true).Size==new Size(160,60),"min");
        using var b=new Bitmap(768,216);
        using(var g=Graphics.FromImage(b)){g.Clear(Color.Black);g.FillRectangle(Brushes.BlueViolet,376,80,16,16);}
        var sm=new Sampler();
        Check(sm.Analyze(b).purple>=.003&&sm.Analyze(b).diff==0,"purple icon");
        using(var g=Graphics.FromImage(b))g.Clear(Color.Red);
        Check(Sampler.Measure(b).down,"red");
        using(var g=Graphics.FromImage(b))g.Clear(Color.Lime);
        Check(Sampler.Measure(b).ratio==1,"green");
        using var form=new MainForm(new("","",8765,"",false,"",new()),true);
        using var overlay=new Overlay(s,Box.Defaults());
        Check(form.Handle!=0&&overlay.Handle!=0&&overlay.TopMost&&overlay.Result.Length==5,"WinForms");
        Check(!Box.ValidLayout([Box.Defaults()[0]])&&!Box.ValidLayout(Enumerable.Repeat(Box.Defaults()[0],18).ToArray()),"layout limits");
        foreach(int n in new[]{4,6,8,16})
        {
            while(overlay.Result.Length<n+1)overlay.AddTeammate();
            var layout=overlay.Result;
            Check(Box.ValidLayout(layout)&&layout.Length==n+1&&layout[^1]==Box.Defaults()[^1]&&
                  overlay.Title(n)==$"P{n} 自身"&&overlay.Title(n-1)==$"P{n-1}","self always last");
            Check(layout.All(box=>s.Contains(box.Pixels(s)))&&layout.Distinct().Count()==layout.Length,"in bounds");
            if(n>4)Check(overlay.Selected==n-1&&layout[4].Y>layout[3].Y,"select new ally");
            if(n>=8)Check(layout[6].X>layout[3].X,"wrap right");
            var local=layout[n-1].Pixels(new Rectangle(Point.Empty,s.Size));
            Check(Overlay.Adjust(local,10,8,2,s.Size,false).Width==local.Width+8,"resize teammate");
            var cfg=new Settings("","",8765,"",false,"test",new(){["test"]=layout});
            var copy=JsonSerializer.Deserialize<Settings>(JsonSerializer.Serialize(cfg))!;
            Check(copy.Layouts["test"].SequenceEqual(layout),"settings round trip");
            var bars=Enumerable.Repeat(new Bar(.9,false),n).ToArray();
            bars[0]=new Bar(.2,true);
            string summary=MainForm.Summary(bars);
            Check(summary.Contains($"P{n} ")&&(n<=4||summary.Contains($"{n}人")&&summary.Contains("危 1")),"HP summary");
            overlay.RemoveTeammate();
            Check(overlay.Result.Length==n&&overlay.Result[^1]==layout[^1],"remove teammate");
            overlay.Undo();
            Check(overlay.Result.SequenceEqual(layout),"undo removal");
        }
        overlay.AddTeammate();
        Check(overlay.Result.Length==Box.MaxPlayers+1,"cap");
        overlay.RestoreDefaults();
        Check(overlay.Result.SequenceEqual(Box.Defaults()),"reset to four");
        overlay.Undo();
        Check(overlay.Result.Length==Box.MaxPlayers+1,"undo reset");
        for(int i=0;i<Box.MaxPlayers;i++)overlay.RemoveTeammate();
        Check(overlay.Result.SequenceEqual(new[]{Box.Defaults()[0],Box.Defaults()[^1]})&&overlay.Title(1)=="P1 自身","solo");
        overlay.AddTeammate();
        Check(overlay.Result[1]==Box.Defaults()[1],"first ally");
        overlay.Undo();
        Check(overlay.Result.Length==2,"undo add");
    }
    internal static async Task Interop(int port,string pin,string code)
    {
        using var cts=new CancellationTokenSource(10000);
        var ct=cts.Token;
        string token="";
        foreach(int n in new[]{1,4,6,8,16})
        {
            using var link=new Link("127.0.0.1",port,pin,true);
            await link.Certificate(ct);
            token=await link.Login(token==""?code:"",token,ct);
            await link.Send(new Frame(Enumerable.Repeat(new Bar(.85,false),n).ToArray(),null,0),n,ct);
            Check(link.State.Length>0,$"cross-language session {n}");
        }
    }
    internal static int Run(string file,Func<Task>? extra)
    {
        try
        {
            Test();
            if(extra!=null)Task.Run(extra).GetAwaiter().GetResult();
            File.WriteAllText(file,$"PASS {count} checks");return 0;
        }
        catch(Exception e){File.WriteAllText(file,e.ToString());return 1;}
    }
}
