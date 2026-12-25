import asyncio, base64, io, ssl, tempfile, time, statistics
from pathlib import Path
import aiohttp
from PIL import Image, ImageDraw, ImageFont
from host import Host, BODY

def require(ok,detail):
    if not ok:
        raise RuntimeError(str(detail))

def sample():
    im=Image.new('RGB',(840,260),(26,28,38))
    draw=ImageDraw.Draw(im)
    font=ImageFont.truetype('msyh.ttc',44)
    draw.text((40,35),'#A 召唤一只鼠巨魔',fill='white',font=font)
    draw.text((40,145),'#B 赐福：全队治疗药水',fill='white',font=font)
    buf=io.BytesIO()
    im.save(buf,'PNG')
    return base64.b64encode(buf.getvalue()).decode()

def horizontal_sample():
    im=Image.new('RGB',(1024,288),(26,28,38))
    draw=ImageDraw.Draw(im)
    font=ImageFont.truetype('msyh.ttc',44)
    for x,y,text in [(180,25,'#A'),(490,25,'34'),(760,25,'#B'),
                     (130,120,'子弹横飞'),(710,120,'屏住呼吸')]:
        draw.text((x,y),text,font=font,fill='white')
    buf=io.BytesIO()
    im.save(buf,'PNG')
    return buf.getvalue()

def benchmark(h):
    data=horizontal_sample()
    durations=[]
    for _ in range(5):
        start=time.perf_counter()
        r=h.ocr.recognize_bytes(data)
        durations.append((time.perf_counter()-start)*1000)
        opts=h.options(r['lines'],r['text'],r['width'],r['height'])
        require([(o.tag,o.text) for o in opts]==[('#A','子弹横飞'),('#B','屏住呼吸')],r['text'])
    return f'1024x288 CPU n=5 median={statistics.median(durations):.1f}ms mean={statistics.mean(durations):.1f}ms'

async def smoke():
    with tempfile.TemporaryDirectory() as folder:
        h=Host(Path(folder),'127.0.0.1',True)
        await h.start()
        try:
            require(len(h.live)==4,h.error)
            ctx=ssl.create_default_context(cadata=h.der)
            async def tls():
                return await asyncio.open_connection(*h.live['api_port'],ssl=ctx,server_hostname='api.twitch.tv')
            r,w=await tls()
            w.close()
            await w.wait_closed()
            require(h.http_ok==0,'empty HTTPS')
            for path in ['users?login=rat','streams?user_id=420']:
                r,w=await tls()
                w.write(f'GET /helix/{path} HTTP/1.1\r\nHost: api.twitch.tv\r\n\r\n'.encode())
                require((await r.read()).endswith(BODY),path)
                w.close()
            ir,iw=await asyncio.open_connection(*h.live['irc_port'])
            iw.write(b'JOIN #other\r\nPING :hello\r\n')
            require(await ir.readline()==b'PONG :hello\r\n','pong')
            async with aiohttp.ClientSession(cookie_jar=aiohttp.CookieJar(unsafe=True)) as s:
                admin=h.origin+'/api/v2/'
                headers={'Origin':h.origin,'X-Director':'1'}
                async def request(method,url,code=200,b=None,head=headers,ssl_arg=True):
                    async with s.request(method,url,json=b,headers=head,ssl=ssl_arg) as res:
                        text=await res.text()
                        require(res.status==code,(url,code,res.status,text[:140]))
                        return await res.json()
                await request('GET',admin+'status',401)
                await request('POST',h.origin+'/login',b={'ticket':h.make_ticket().split('#')[1]})
                for p in ['/','/app.js','/app.css']:
                    async with s.get(h.origin+p) as resp:
                        require(resp.status==200 and len(await resp.read())>500,p)
                async def change(m,path,data={},status=200):
                    return await request(m,admin+path,status,data,dict(headers,**{'If-Match':f'"{h.db.doc["revision"]}"'}))
                await request('PATCH',admin+'config',412,{'enabled':False},dict(headers,**{'If-Match':'"0"'}))
                await request('POST',admin+'vote',403,{'vote':'#C'},dict(headers,Origin='http://example.invalid'))
                await change('PATCH','config',{'personality':'cruel'})
                word=dict(name='测试词',polarity='bad',weight=4,enabled=True,note='自检')
                key=(await change('POST','keywords',word,201))['id']
                async def score(n):
                    res=await request('POST',admin+'keywords/preview',b={'text':'测试词'})
                    require(res['result']['score']==n,res)
                await score(-4)
                await change('PATCH','keywords/'+key,{'enabled':False})
                await score(0)
                await change('PATCH','keywords/'+key,{'enabled':True,'weight':2})
                await score(-2)
                await change('DELETE','keywords/'+key)
                await score(0)
                k=next(iter(h.db.doc['terms']))
                await change('DELETE','keywords/'+k)
                await change('POST','keywords/'+k+'/reset')
                iw.write(b'PING :hot\r\n')
                require(await ir.readline()==b'PONG :hot\r\n','hot reload lost IRC')
                url='https://127.0.0.1:'+str(h.live['ingest_port'][1])+'/api/'
                pin=aiohttp.Fingerprint(bytes.fromhex(h.pin))
                async with s.get(url+'ca.crt',ssl=pin) as res:
                    require(await res.read()==h.der,'certificate')
                code=(await request('POST',admin+'pairings',b={}))['code']
                await request('GET',url+'v2/session',401,None,{},pin)
                data=await request('POST',url+'v2/pair',200,{'code':code},{},pin)
                auth={'Authorization':'Bearer '+data['token']}
                await request('GET',url+'v2/session',200,None,auth,pin)
                await request('GET',url+'v2/config',404,None,auth,pin)
                frame=dict(seq=1,session_id=data['session_id'],hp_stats={'bars':[dict(ratio=.9,down=False)]*4},ext='.png',image_b64=sample())
                await request('POST',url+'v2/frame',202,frame,auth,pin)
                await request('POST',url+'v2/frame',409,frame,auth,pin)
                for bad in [[], {}, [dict(ratio=.9,down=False)]*17]:
                    await request('POST',url+'v2/frame',422,dict(frame,seq=2,hp_stats=dict(bars=bad)),auth,pin)
                try:
                    vote=await asyncio.wait_for(ir.readline(),18)
                except TimeoutError:
                    raise RuntimeError((h.ocr.language,h.ocr_error,h.text))
                require(vote==b':Rat0!rat0@user.tmi.twitch.tv PRIVMSG #other :#A\r\n',vote)
                status=await request('GET',admin+'status')
                details=status['history'][0]['options']
                require([o['tag'] for o in details]==['#A','#B'] and all(o['text'] for o in details),details)
                await request('POST',admin+'vote',b=dict(vote='#E'))
                require((await ir.readline()).endswith(b'PRIVMSG #other :#E\r\n'),'manual')
                direct='http://127.0.0.1:'+str(h.live['mod_port'][1])
                secure='https://127.0.0.1:'+str(h.live['api_port'][1])
                ping=await request('GET',direct+'/api/v2/mod/ping',head={})
                require(ping['irc_port']==h.live['irc_port'][1] and ping['boot_id']==h.boot,ping)
                for route in ('users?login=rat','streams?user_id=420'):
                    async with s.get(direct+'/helix/'+route) as response:
                        require(await response.read()==BODY,'HTTP Helix')
                h.last_time-=60
                report=dict(map=dict(name='末路堡垒',progress=.85),combat=dict(has_horde=True),
                            players=[dict(player_id='p1',profile_index=1,perm_hp_ratio=.5)],
                            vote=dict(vote_key='smoke',activated=True,options=[
                                dict(tag='#A',template_id='twitch_health_regen'),
                                dict(tag='#B',template_id='twitch_spawn_rat_ogre')]))
                path='/api/v2/mod/state'
                first=await request('POST',secure+path,200,report,{},pin)
                require(first['decision']['choice']=='#B' and first['decision']['source']=='smart',first)
                require((await ir.readline()).endswith(b'PRIVMSG #other :#B\r\n'),'mod IRC')
                again=await request('POST',direct+path,200,report,{})
                require(first==again and h.history[0]['data_source']=='mod','mod dedup')
                iw.write(b'PING :once\r\n')
                require(await ir.readline()==b'PONG :once\r\n','duplicate IRC')
                require((await request('GET',admin+'status'))['templates_count']==50,'templates')
                iw.close()
                timing=await asyncio.to_thread(benchmark,h)
                return 'PASS TLS/IRC/HTTPS/OCR Mod HTTP+HTTPS '+h.ocr.language+' CRUD hot manual '+timing
        finally:
            await h.close()
