using System.Text;
using System.Text.Json;
using System.Net;
using System.Security.Cryptography;
using System.Security.Cryptography.X509Certificates;
using Microsoft.Win32;

namespace DirectorClient;

internal static class Files
{
    internal static readonly string Dir = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),"VermintwitchDirector","Client");
    internal static string At(string name) => Path.Combine(Dir,name);
    internal static T? Read<T>(string file) => File.Exists(file) ? JsonSerializer.Deserialize<T>(File.ReadAllBytes(file)) ?? throw new InvalidDataException(file) : default;
    internal static void Save<T>(string file,T data)
    {
        Directory.CreateDirectory(Path.GetDirectoryName(file)!);
        var tmp=file+"."+Guid.NewGuid().ToString("N");
        using(var fs=new FileStream(tmp,FileMode.CreateNew,FileAccess.Write,FileShare.None))
        {
            JsonSerializer.Serialize(fs,data);
            fs.Flush(true);
        }
        File.Move(tmp,file,true);
    }
}

internal static class Trust
{
    public static readonly string[] Domains=["api.twitch.tv","irc.chat.twitch.tv"];
    public static bool Lan(string ip)
    {
        if(!IPAddress.TryParse(ip,out var addr)||addr.ToString()!=ip) return false;
        var b=addr.GetAddressBytes();
        return b.Length==4 && (b[0]==10 || b[0]==192&&b[1]==168 || b[0]==172&&b[1]>=16&&b[1]<=31);
    }
    public static string Pin(byte[] der)=>Convert.ToHexString(SHA256.HashData(der));
    public static void Verify(byte[] der,string pin)
    {
        if(der.Length>16384 || Pin(der)!=pin) throw new InvalidDataException("SHA-256 指纹不符");
        using var c=X509CertificateLoader.LoadCertificate(der);
        var san=c.Extensions.OfType<X509SubjectAlternativeNameExtension>().Single();
        var basic=c.Extensions.OfType<X509BasicConstraintsExtension>().Single();
        var eku=c.Extensions.OfType<X509EnhancedKeyUsageExtension>().Single();
        var usage=c.Extensions.OfType<X509KeyUsageExtension>().Single().KeyUsages;
        var required=X509KeyUsageFlags.DigitalSignature|X509KeyUsageFlags.KeyCertSign|X509KeyUsageFlags.KeyEncipherment;
        var expected=new SubjectAlternativeNameBuilder();
        expected.AddDnsName(Domains[0]);
        if(san.EnumerateIPAddresses().Any()) expected.AddIpAddress(IPAddress.Loopback);
        if(!c.RawData.SequenceEqual(der)||c.HasPrivateKey||c.Subject!=c.Issuer||
           c.GetNameInfo(X509NameType.SimpleName,false)!="VermintwitchDirector Root CA"||
           DateTime.Now<c.NotBefore||DateTime.Now>c.NotAfter||
           !san.RawData.SequenceEqual(expected.Build().RawData)||
           !basic.CertificateAuthority||!basic.HasPathLengthConstraint||basic.PathLengthConstraint!=0||
           eku.EnhancedKeyUsages.Count!=1||eku.EnhancedKeyUsages[0].Value!="1.3.6.1.5.5.7.3.1"||
           usage!=required||c.SignatureAlgorithm.Value!="1.2.840.113549.1.1.11")
            throw new InvalidDataException("非预期的导演证书或证书已过期");
        var rd=new System.Formats.Asn1.AsnReader(der,System.Formats.Asn1.AsnEncodingRules.DER).ReadSequence();
        var content=rd.ReadEncodedValue();
        rd.ReadEncodedValue();
        var signature=rd.ReadBitString(out _);
        using var key=c.GetRSAPublicKey();
        if(key==null||key.KeySize<2048||!key.VerifyData(content.Span,signature,HashAlgorithmName.SHA256,RSASignaturePadding.Pkcs1))
            throw new InvalidDataException("自签名校验失败");
    }
}

internal record ProxyValue(bool Exists,string Text,RegistryValueKind Kind=RegistryValueKind.String);
internal record ProxyState(ProxyValue Before,ProxyValue After);
internal interface IProxy
{
    bool Enabled {get;}
    ProxyValue Read();
    void Replace(ProxyValue expected,ProxyValue value);
    ProxyState? State {get;set;}
}

internal sealed class ProxyLease(IProxy io)
{
    public static string Add(string original)
    {
        var fields=original.Split(';').ToList();
        bool local=fields.RemoveAll(x=>x.Trim().Equals("<local>",StringComparison.OrdinalIgnoreCase))>0;
        if(string.IsNullOrWhiteSpace(original)) fields.Clear();
        foreach(var dns in Trust.Domains)
            if(!fields.Any(x=>x.Trim().Equals(dns,StringComparison.OrdinalIgnoreCase))) fields.Add(dns);
        if(local||string.IsNullOrWhiteSpace(original)) fields.Add("<local>");
        return string.Join(';',fields);
    }
    public void Apply()
    {
        if(io.State!=null) throw new IOException("请先恢复旧代理设置");
        if(!io.Enabled) return;
        var old=io.Read();
        var next=old with { Exists=true, Text=Add(old.Text) };
        if(old==next) return;
        io.State=new(old,next);
        io.Replace(old,next);
        if(io.Read()!=next) throw new IOException("代理例外写入不一致");
    }
    public void Restore()
    {
        if(io.State is not {} tx) return;
        var current=io.Read();
        if(current==tx.After) io.Replace(current,tx.Before);
        if(io.Read()!=tx.Before) throw new IOException("代理例外已被外部修改，未覆盖。请在恢复页核对差异。");
        io.State=null;
    }
}

internal record Plan(string Ip,string Pin,byte[] Der,bool Keep);
internal record MachineState(string Id,string Fingerprint,bool Keep,byte[] Before,byte[] Block,bool NewRoot=false);
internal enum RootStatus { Absent,Present,Conflict }
internal interface IMachine
{
    MachineState? State {get;set;}
    byte[] Hosts();
    void Replace(byte[] expected,byte[] data);
    RootStatus Check(string pin);
    void Add(byte[] der,string id);
    void RemoveOwned(string pin,string id);
    void Flush();
}

internal sealed class MachineLease(IMachine io)
{
    static byte[] Block(byte[] original,string ip,string id)
    {
        if(!Trust.Lan(ip)||original.Contains((byte)0)||original.Length>1_000_000)
            throw new InvalidDataException("请检查内网 IPv4 和 hosts 编码或大小");
        var text=Encoding.Latin1.GetString(original);
        if(original.AsSpan().StartsWith(new byte[]{239,187,191})) text=text[3..];
        if(text.Contains("VermintwitchDirector V2",StringComparison.OrdinalIgnoreCase))
            throw new IOException("hosts 存在旧导演标记，请先核对原有映射");
        var missing=Trust.Domains.ToList();
        foreach(var line in text.Split('\n'))
        {
            var parts=line.Split('#')[0].Split((char[]?)null,StringSplitOptions.RemoveEmptyEntries);
            foreach(var alias in parts.Skip(1))
            {
                string name=alias.TrimEnd('.').ToLowerInvariant();
                if(!Trust.Domains.Contains(name)) continue;
                if(parts[0]!=ip) throw new IOException("hosts 已有其他地址映射 "+name+"，未改动");
                missing.Remove(name);
            }
        }
        if(missing.Count==0) return [];
        string nl=text.Contains('\n')&&!text.Contains("\r\n")?"\n":"\r\n";
        string prefix=text.Length>0&&!text.EndsWith('\n')?nl:"";
        return Encoding.ASCII.GetBytes(prefix+"# BEGIN VermintwitchDirector V2 "+id+nl+
            string.Concat(missing.Select(n=>ip+" "+n+nl))+"# END VermintwitchDirector V2 "+id+nl);
    }

    public void Apply(Plan p)
    {
        if(io.State!=null) throw new IOException("先恢复旧事务");
        Trust.Verify(p.Der,p.Pin);
        var cert=io.Check(p.Pin);
        if(cert==RootStatus.Conflict) throw new IOException("存在同主题异指纹证书，操作已中止。请核对 V1 与 V2 身份。");
        var id=Guid.NewGuid().ToString("N");
        var before=io.Hosts();
        var block=Block(before,p.Ip,id);
        var state=new MachineState(id,p.Pin,p.Keep,before,block);
        io.State=state;
        if(cert==RootStatus.Absent)
        {
            io.Add(p.Der,id);
            if(io.Check(p.Pin)!=RootStatus.Present) throw new IOException("证书签入失败");
            io.State=state with {NewRoot=true};
        }
        if(block.Length>0)
        {
            var target=before.Concat(block).ToArray();
            io.Replace(before,target);
            if(!io.Hosts().SequenceEqual(target)) throw new IOException("hosts 校验失败");
        }
        io.Flush();
    }
    public void Restore()
    {
        if(io.State is not {} tx) return;
        var errors=new List<string>();
        try
        {
            var current=io.Hosts();
            if(tx.Block.Length>0&&!current.SequenceEqual(tx.Before))
            {
                int pos=current.AsSpan().IndexOf(tx.Block);
                if(pos<0)
                {
                    var text=Encoding.Latin1.GetString(current);
                    if(text.Contains(tx.Id)||Trust.Domains.Any(s=>text.Contains(s,StringComparison.OrdinalIgnoreCase)))
                        throw new IOException("hosts 块已变化，请核对残留，未覆盖");
                }
                else
                {
                    if(current.AsSpan().LastIndexOf(tx.Block)!=pos) throw new IOException("hosts 块重复");
                    int skip=0;
                    if(pos+tx.Block.Length<current.Length)
                        while(tx.Block[skip]==10||tx.Block[skip]==13) skip++;
                    var target=current[..(pos+skip)].Concat(current[(pos+tx.Block.Length)..]).ToArray();
                    io.Replace(current,target);
                    if(!io.Hosts().SequenceEqual(target)) throw new IOException("hosts 恢复核验失败");
                }
            }
        }
        catch(Exception e){errors.Add(e.Message);}
        try{io.Flush();}catch(Exception e){errors.Add(e.Message);}
        if(tx.NewRoot&&!tx.Keep)
            try{io.RemoveOwned(tx.Fingerprint,tx.Id);}catch(Exception e){errors.Add(e.Message);}
        if(errors.Count!=0) throw new IOException(string.Join(" / ",errors));
        io.State=null;
    }
}
