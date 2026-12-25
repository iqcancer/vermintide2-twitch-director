import copy, datetime, hashlib, ipaddress, json, os, re, secrets, ssl, uuid
from pathlib import Path
import win32crypt
from templates import lookup
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization as ser
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID
from director import _GOOD_KEYWORDS, _BAD_KEYWORDS, PREVIOUS_SEED, DEFAULT_SPEECH_TEMPLATES, classify_option, match_key

def protect(b):
    return win32crypt.CryptProtectData(b, None, None, None, None, 1).hex()

def reveal(s):
    return win32crypt.CryptUnprotectData(bytes.fromhex(s), None, None, None, 1)[1]

def save(path, obj):
    temp = path.with_suffix('.new')
    with temp.open('w', encoding='utf8') as f:
        json.dump(obj, f, ensure_ascii=False, indent=2, allow_nan=False)
        f.flush()
        os.fsync(f.fileno())
    os.replace(temp, path)

def validate_certificate(cert):
    cert.verify_directly_issued_by(cert)
    ext = cert.extensions.get_extension_for_class
    names = list(ext(x509.SubjectAlternativeName).value)
    dns = x509.DNSName('api.twitch.tv')
    loop = x509.IPAddress(ipaddress.IPv4Address('127.0.0.1'))
    usage = ext(x509.KeyUsage).value
    now = datetime.datetime.now(datetime.UTC)
    if not (cert.not_valid_before_utc <= now < cert.not_valid_after_utc and
            cert.subject.get_attributes_for_oid(NameOID.COMMON_NAME)[0].value=='VermintwitchDirector Root CA' and
            ext(x509.BasicConstraints).value == x509.BasicConstraints(True,0) and
            usage.key_cert_sign and usage.digital_signature and usage.key_encipherment and
            names in ([dns],[dns,loop]) and
            list(ext(x509.ExtendedKeyUsage).value)==[ExtendedKeyUsageOID.SERVER_AUTH]):
        raise ValueError('证书已过期或属性不符，停止服务')

def encrypted(cert,key):
    validate_certificate(cert)
    if not isinstance(key,rsa.RSAPrivateKey) or key.key_size<2048 or key.public_key()!=cert.public_key():
        raise ValueError('证书与 RSA 私钥不匹配')
    pw = secrets.token_hex(32).encode()
    pem = key.private_bytes(ser.Encoding.PEM,ser.PrivateFormat.PKCS8,ser.BestAvailableEncryption(pw))
    return dict(cert=cert.public_bytes(ser.Encoding.PEM).decode(),key=pem.decode(),pw=protect(pw))

def legacy(folder):
    # Import only the directory explicitly selected in the local GUI.
    cert=x509.load_pem_x509_certificate((folder/'ca.crt').read_bytes())
    if x509.load_pem_x509_certificate((folder/'server.pem').read_bytes())!=cert:
        raise ValueError('V1 必须使用同一张自签证书')
    key=ser.load_pem_private_key((folder/'server.key').read_bytes(),password=None)
    return encrypted(cert,key),cert.fingerprint(hashes.SHA256()).hex().upper()

def identity(folder):
    path = folder/'identity.json'
    now = datetime.datetime.now(datetime.UTC)
    if not path.exists():
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'VermintwitchDirector Root CA'),
                          x509.NameAttribute(NameOID.ORGANIZATION_NAME, 'VermintwitchDirector')])
        cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name)
                .public_key(key.public_key()).serial_number(x509.random_serial_number())
                .not_valid_before(now-datetime.timedelta(days=1))
                .not_valid_after(now+datetime.timedelta(days=825))
                .add_extension(x509.BasicConstraints(True, 0), True)
                .add_extension(x509.SubjectAlternativeName([x509.DNSName('api.twitch.tv')]), False)
                .add_extension(x509.KeyUsage(True,False,True,False,False,True,False,False,False), True)
                .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), False)
                .sign(key, hashes.SHA256()))
        save(path,encrypted(cert,key))
    data = json.loads(path.read_text('utf8'))
    cert = x509.load_pem_x509_certificate(data['cert'].encode())
    validate_certificate(cert)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    bundle = folder/'tls-encrypted.pem'
    try:
        bundle.write_text(data['cert']+data['key'],encoding='ascii')
        ctx.load_cert_chain(bundle, password=reveal(data['pw']))
    finally:
        bundle.unlink(missing_ok=True)
    der = cert.public_bytes(ser.Encoding.DER)
    return ctx, der, hashlib.sha256(der).hexdigest().upper()

def private(ip):
    addr = ipaddress.IPv4Address(ip)
    return any(addr in ipaddress.ip_network(n) for n in ['10.0.0.0/8','192.168.0.0/16','172.16.0.0/12','127.0.0.0/8'])

def clean(name):
    name = ' '.join(name.lower().split())
    return re.sub(r'\s+', '', name) if re.search('[一-鿿]',name) else name

def seed(entries=None):
    table = {}
    for name, val in (entries if entries is not None else _GOOD_KEYWORDS+_BAD_KEYWORDS):
        key = 'builtin.'+hashlib.sha256(name.encode()).hexdigest()[:16]
        table[key] = dict(id=key, name=name, weight=abs(val), enabled=True,
                          polarity='good' if val>0 else 'bad',note='',source='builtin')
    return table

BASE = seed()
OLD_BASE = seed(PREVIOUS_SEED.items())

def merge_builtins(doc):
    table = doc['terms']
    # Old V2 did not record tombstones. Missing entries from its known factory
    # inventory were user deletions, not candidates for automatic reinstatement.
    hidden = set(doc.get('hidden_builtin_ids', []))
    if 'hidden_builtin_ids' not in doc:
        hidden.update(OLD_BASE.keys() - table.keys())
    for key in hidden:
        if key in BASE and table.get(key, {}).get('source') == 'builtin':
            table.pop(key)
    doc['hidden_builtin_ids'] = sorted(hidden)
    names = {match_key(row['name']) for row in table.values()}
    for key, default in BASE.items():
        if key in hidden:
            continue
        if key in table:
            if key in OLD_BASE and table[key] == OLD_BASE[key] and default != OLD_BASE[key]:
                table[key] = default.copy()
            continue
        name = match_key(default['name'])
        if name not in names:
            table[key] = default.copy()
            names.add(name)

def compile_terms(table):
    seen = set()
    active = {}
    for row in table.values():
        name = row['name']
        if not (type(name)==str and 1<=len(name.strip())<=64 and type(row['weight'])==int
                and 1<=row['weight']<=10 and row['polarity'] in ('good','bad')
                and type(row['enabled'])==bool and type(row['note'])==str and len(row['note'])<=256
                and all(ord(c)>=32 for c in name)):
            raise ValueError('请检查名称、倾向、权重 1–10 和备注')
        word = clean(name)
        if word in seen:
            raise FileExistsError('名称重复，请编辑原词条')
        seen.add(word)
        # Validation uses legacy identity. Only the runtime index folds OCR
        # variants, preferring custom over edited over factory definitions.
        key = match_key(word)
        if row['enabled'] and key:
            priority = (row.get('source') != 'builtin', row != BASE.get(row.get('id')), word == key)
            if key not in active or priority > active[key][0]:
                weight = row['weight'] if row['polarity']=='good' else -row['weight']
                active[key] = priority, weight
    return ([(k,w) for k,(_,w) in active.items() if w>0],
            [(k,w) for k,(_,w) in active.items() if w<0])

def upgrade_config(config):
    pools = config.get('speech_templates',{})
    if isinstance(pools,dict):
        # Do not mutate the old document while validating a shallow copy.
        config['speech_templates'] = copy.deepcopy(DEFAULT_SPEECH_TEMPLATES | pools)
    config.setdefault('decision_mode','smart')
    config.setdefault('multi_target_threshold',7)
    config.setdefault('mod_broadcast',True)
    # Old installations may already be using 8767 for another listener.
    used = {config[k] for k in ('api_port','irc_port','ingest_port')}
    config.setdefault('mod_port',next(port for port in range(8767,8771) if port not in used))
    return config

def normalize_speech(pools):
    if not isinstance(pools,dict) or pools.keys()!=DEFAULT_SPEECH_TEMPLATES.keys():
        raise ValueError('台词模板需要四个分组')
    result = {}
    for key,lines in pools.items():
        if not isinstance(lines,list) or len(lines)>50:
            raise ValueError('每组最多 50 条台词')
        result[key] = []
        for line in lines:
            if not isinstance(line,str) or any(ord(ch)<32 for ch in line):
                raise ValueError('台词必须为不含控制字符的文本')
            line = line.strip()
            if len(line)>120:
                raise ValueError('每条台词最多 120 字')
            if line:
                result[key].append(line)
    return result

def validate(c):
    c['speech_templates'] = normalize_speech(c.get('speech_templates'))
    limits = dict(api_port=(1,65535),irc_port=(1,65535),ingest_port=(1,65535),
                  mod_port=(1,65535),multi_target_threshold=(5,16),
                  vote_repeat=(1,5),min_options=(2,8),vote_cooldown_sec=(2,300),timeout_sec=(1,15))
    for key, (lo, hi) in limits.items():
        if type(c[key])!=int or not lo<=c[key]<=hi:
            raise ValueError(f'{key} 范围 {lo}–{hi}')
    if len({c['api_port'],c['irc_port'],c['ingest_port'],c['mod_port'],8766})!=5 or not private(c['bind_ip']):
        raise ValueError('仅支持私网 IPv4，端口不得重复')
    if c['personality'] not in ['mischievous','merciful','cruel','chaos'] or any(
            type(c[k])!=bool for k in ['enabled','llm_enabled','mod_broadcast']) or c['decision_mode'] not in ('smart','classic'):
        raise ValueError('无效策略')
    if not all(type(c[k])==str and len(c[k])<=512 for k in ['base_url','model']):
        raise ValueError('模型配置无效')
    if c['llm_enabled'] and (not c['base_url'].startswith('https://') or not c['model']):
        raise ValueError('启用模型需要 HTTPS 地址和模型名')

class Store:
    def __init__(self, folder, ip):
        self.path = folder/'state.json'
        self.backup = folder/'state.bak'
        self.warning = ''
        if self.path.exists() or self.backup.exists():
            for path in [self.path,self.backup]:
                try:
                    doc = json.loads(path.read_text('utf8'))
                    if doc['schema']!=2:
                        raise RuntimeError('不支持此版本的配置')
                    validate(upgrade_config(doc['config'].copy()))
                    compile_terms(doc['terms'])
                    break
                except (OSError,ValueError,KeyError,TypeError):
                    if path==self.backup:
                        raise
                    self.warning = '主配置损坏，已读取备份，请检查配置'
        else:
            config = dict(bind_ip=ip,api_port=443,irc_port=6667,ingest_port=8765,vote_repeat=1,
                          enabled=True,personality='mischievous',min_options=2,vote_cooldown_sec=12,
                          llm_enabled=False,base_url='',model='',timeout_sec=5)
            validate(upgrade_config(config))
            doc = dict(schema=2,revision=1,config=config,terms=copy.deepcopy(BASE),hidden_builtin_ids=[],secret='',token='')
            save(self.path,doc)
        merged = copy.deepcopy(doc)
        upgrade_config(merged['config'])
        validate(merged['config'])
        merge_builtins(merged)
        if merged != doc:
            compile_terms(merged['terms'])
            merged['revision'] += 1
            save(self.backup,doc)
            save(self.path,merged)
            doc = merged
        self.doc = doc
        self.index = compile_terms(doc['terms'])

    @property
    def cfg(self):
        return self.doc['config']

    def change(self, fn):
        d = copy.deepcopy(self.doc)
        fn(d)
        validate(d['config'])
        idx = compile_terms(d['terms'])
        d['revision'] += 1
        save(self.backup,self.doc)
        save(self.path,d)
        self.doc,self.index = d,idx

    def config(self, patch):
        if not patch.keys()<=self.cfg.keys():
            raise ValueError('不允许的参数')
        def edit(d):
            d['config'].update(patch)
            if self.cfg['base_url']!=d['config']['base_url']:
                d['secret']=''
        self.change(edit)

    def terms(self, action, key, patch, preview=None):
        key = key or str(uuid.uuid4())
        def edit(d):
            table=d['terms']
            if action=='reset':
                table[key]=copy.deepcopy(BASE[key])
                if key in d['hidden_builtin_ids']:
                    d['hidden_builtin_ids'].remove(key)
            elif action=='DELETE':
                del table[key]
                if key in BASE and key not in d['hidden_builtin_ids']:
                    d['hidden_builtin_ids'].append(key)
            else:
                if not patch.keys()<={'name','weight','enabled','polarity','note'}:
                    raise ValueError('字段错误')
                if action=='POST':
                    table[key]=dict(id=key,name='',weight=1,polarity='good',enabled=True,note='',source='custom')
                table[key].update(patch)
        if preview is not None:
            d=copy.deepcopy(self.doc)
            if patch:
                edit(d)
            key_name = match_key(preview)
            tid = key_name if lookup(key_name) or key_name.startswith('twitch_') else ''
            return vars(classify_option('#A',preview,*compile_terms(d['terms']),template_id=tid))
        self.change(edit)
        return key
