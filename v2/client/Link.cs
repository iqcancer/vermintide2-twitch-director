using System.Net;
using System.Net.Sockets;
using System.Net.Http.Headers;
using System.Net.Http.Json;
using System.Net.Security;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;

namespace DirectorClient;

internal record Settings(string Ip,string Pin,int Port,string Token,bool Keep,string ScreenId,Dictionary<string,Box[]> Layouts)
{
    public static Settings Load()=>Files.Read<Settings>(Files.At("settings.json"))??new("","",8765,"",false,"",new());
    public void Save()=>Files.Save(Files.At("settings.json"),this);
    public static string Seal(string s)=>Convert.ToBase64String(ProtectedData.Protect(Encoding.UTF8.GetBytes(s),null,DataProtectionScope.CurrentUser));
    public string Open()=>Encoding.UTF8.GetString(ProtectedData.Unprotect(Convert.FromBase64String(Token),null,DataProtectionScope.CurrentUser));
}

internal sealed class Link : IDisposable
{
    readonly HttpClient http;
    readonly string pin;
    readonly string ip;
    string session="";
    long seq;
    long last;
    public string State {get;private set;}="";
    public Link(string address,int port,string fingerprint,bool isolated=false)
    {
        if(!(isolated?address=="127.0.0.1":Trust.Lan(address))||fingerprint.Length!=64||!fingerprint.All(Uri.IsHexDigit))
            throw new InvalidDataException("请输入专用局域网 IPv4 与完整的 64 位指纹");
        pin=fingerprint;
        ip=address;
        var handler=new SocketsHttpHandler
        {
            UseProxy=false,AllowAutoRedirect=false,UseCookies=false,
            ConnectCallback=async (_,ct)=>{
                var sock=new Socket(SocketType.Stream,ProtocolType.Tcp);
                try{await sock.ConnectAsync(IPAddress.Parse(address),port,ct);return new NetworkStream(sock,true);}
                catch{sock.Dispose();throw;}
            },
            SslOptions=new SslClientAuthenticationOptions
            {
                RemoteCertificateValidationCallback=(_,cert,_,errors)=>{
                    if(cert==null||errors.HasFlag(SslPolicyErrors.RemoteCertificateNameMismatch))return false;
                    try{Trust.Verify(cert.GetRawCertData(),pin);return true;}catch{return false;}
                }
            }
        };
        http=new HttpClient(handler){BaseAddress=new Uri($"https://api.twitch.tv:{port}/api/"),Timeout=TimeSpan.FromSeconds(7),MaxResponseContentBufferSize=65536};
    }
    public async Task<byte[]> Certificate(CancellationToken ct)
    {
        var bytes=await http.GetByteArrayAsync("ca.crt",ct);
        Trust.Verify(bytes,pin);
        return bytes;
    }
    public async Task<string> Login(string code,string savedToken,CancellationToken ct)
    {
        string token=savedToken;
        if(code.Length!=0)
        {
            var pair=await Request("pair",new{code},ct);
            token=pair.GetProperty("token").GetString()!;
        }
        if(token.Length==0)throw new IOException("请先从服务端管理页生成配对码");
        http.DefaultRequestHeaders.Authorization=new AuthenticationHeaderValue("Bearer",token);
        await Sync(ct);
        return token;
    }
    async Task<JsonElement> Request(string path,object? data,CancellationToken ct)
    {
        using var r=data==null?await http.GetAsync("v2/"+path,ct):await http.PostAsJsonAsync("v2/"+path,data,ct);
        if(!r.IsSuccessStatusCode)
        {
            if(r.StatusCode==HttpStatusCode.Conflict)session="";
            throw new IOException((int)r.StatusCode switch {401 or 403=>"配对失效，请生成新的配对码",409=>"导演已重启，正在重连，请在游戏内重新连接 Twitch",_=>"服务端返回 "+(int)r.StatusCode});
        }
        return await r.Content.ReadFromJsonAsync<JsonElement>(ct);
    }
    void Update(JsonElement r)
    {
        var channels=r.GetProperty("irc").EnumerateArray().Select(x=>x.GetString()).ToArray();
        State=channels.Length==0?"请在游戏内连接或重新连接 Twitch":"IRC 已加入 "+string.Join(", ",channels);
        State+="  "+r.GetProperty("error").GetString();
        if(r.GetProperty("decision") is {ValueKind:JsonValueKind.Object} d)
            State+="  最近投票 "+d.GetProperty("choice").GetString();
    }
    async Task Sync(CancellationToken ct)
    {
        var r=await Request("session",null,ct);
        session=r.GetProperty("session_id").GetString()!;
        seq=r.GetProperty("seq").GetInt64();
        Update(r);
    }
    public async Task Send(Frame? frame,int revision,CancellationToken ct)
    {
        if(session=="")await Sync(ct);
        if(frame?.Image==null&&frame!=null&&Environment.TickCount64-last<4000)return;
        var result=await Request("frame",new{session_id=session,seq=++seq,layout_revision=revision,paused=frame==null,
            hp_stats=new{bars=frame?.Bars},image_b64=frame?.Image,ext=".png",purple_ratio=frame?.Purple},ct);
        last=Environment.TickCount64;
        Update(result);
    }
    public async Task Probe(CancellationToken ct)
    {
        foreach(var dns in Trust.Domains)
            if(!(await Dns.GetHostAddressesAsync(dns,ct)).Any(a=>a.ToString()==ip))throw new IOException("域名解析不匹配，请检查代理 TUN");
        using var probe=new HttpClient(new SocketsHttpHandler{UseProxy=false,AllowAutoRedirect=false,UseCookies=false,
            SslOptions=new SslClientAuthenticationOptions{RemoteCertificateValidationCallback=(_,cert,_,errors)=>
                errors==SslPolicyErrors.None&&cert!=null&&Trust.Pin(cert.GetRawCertData())==pin}});
        probe.MaxResponseContentBufferSize=4096;
        foreach(string route in new[]{"users?login=rat","streams?user_id=420"})
        {
            var json=await probe.GetStringAsync("https://api.twitch.tv/helix/"+route,ct);
            if(json!="{\"data\":[{\"id\":\"420\",\"login\":\"rat\",\"user_login\":\"rat\"}]}")
                throw new IOException("游戏端口 Helix 响应不匹配");
        }
    }
    public void Dispose()=>http.Dispose();
}
