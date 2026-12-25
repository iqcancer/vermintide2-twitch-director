import battle
from templates import TEMPLATES
import asyncio, base64, difflib, hashlib, io, json, re, secrets, time, unicodedata
from collections import deque
from dataclasses import dataclass
from pathlib import Path
from aiohttp import web
from PIL import Image
from director import (DirectorEngine, VoteOption, mod_option, parse_vote_frame, match_key, classify_option,
                      summarize_hp, DEFAULT_SPEECH_TEMPLATES, render_speech)
from ocr_worker import RapidOcrWorker
from state import Store, private, identity, BASE, protect, reveal, normalize_speech

BODY=b'{"data":[{"id":"420","login":"rat","user_login":"rat"}]}'
TAGS = ['#'+letter for letter in 'ABCDEFGH']
NET = ('bind_ip','api_port','irc_port','ingest_port','mod_port')

@dataclass
class Candidate:
    options: list
    sig: str
    hp: dict | None
    start: float
    epoch: int
    event_title: str = ""
    event_score: int = 0
    event_kind: str = "neutral"

    @property
    def quality(self):
        lengths = [len(o.text.strip()) for o in self.options]
        described = len(lengths) if self.event_title else sum(n > 0 for n in lengths)
        return described, len(lengths), bool(self.event_title), sum(lengths)+len(self.event_title)

    @property
    def complete(self):
        return bool(self.event_title) or all(o.text.strip() for o in self.options)

def digest(token):
    return hashlib.sha256(token.encode()).hexdigest()

def duplicate(a,b):
    # The repeated player labels swamp fuzzy similarity, even for opposite
    # events. A missing title with identical empty slots can be an OCR dropout.
    if a.startswith('EVENT:') or b.startswith('EVENT:'):
        if a.startswith('EVENT:') and b.startswith('EVENT:'):
            return match_key(a[6:].partition('|#')[0]) == match_key(b[6:].partition('|#')[0])
        titled,plain = (a,b) if a.startswith('EVENT:') else (b,a)
        return titled.partition('|#')[2] == plain.removeprefix('#')
    def chars(s):
        return {c for c in re.sub(r'#[A-H]:?|\|','',s) if not c.isspace() and not unicodedata.category(c).startswith('P')}
    x,y = chars(a),chars(b)
    return a==b or difflib.SequenceMatcher(None,a,b).ratio()>=.72 or len(x&y)/max(1,len(x|y))>=.70

def checked_png(data):
    with Image.open(io.BytesIO(data),formats=['PNG']) as im:
        if max(im.size)>4096 or im.width*im.height>4000000:
            raise ValueError('PNG 过大')
        im.verify()

@web.middleware
async def errors(req,handler):
    try:
        if req.headers.get('Content-Encoding','identity')!='identity':
            raise web.HTTPUnsupportedMediaType()
        r=await handler(req)
    except web.HTTPException as e:
        r=web.json_response({'message':e.reason},status=e.status)
    except FileExistsError as e:
        r=web.json_response({'message':str(e)},status=409)
    except (ValueError,TypeError,KeyError,AttributeError,IndexError):
        r=web.json_response({'message':'输入或数据格式无效，请检查范围与必填项'},status=422)
    except Exception:
        r=web.json_response({'message':'处理失败，请检查本机配置与磁盘'},status=500)
    r.headers.update({'Cache-Control':'no-store','X-Content-Type-Options':'nosniff',
                      'Content-Security-Policy':"default-src 'self'; frame-ancestors 'none'; object-src 'none'; base-uri 'none'"})
    return r

async def body(req):
    if not req.can_read_body:
        return {}
    if req.content_type!='application/json':
        raise web.HTTPUnsupportedMediaType()
    data=await req.json()
    if not isinstance(data,dict):
        raise ValueError()
    return data

class Host:
    def __init__(self,folder,ip,isolated=False):
        folder.mkdir(exist_ok=True,parents=True)
        self.db=Store(folder,ip)
        self.tls,self.der,self.pin=identity(folder)
        self.isolated=isolated
        self.boot=secrets.token_hex(12)
        self.session=secrets.token_hex(12)
        self.seq=-1
        self.clients={}
        self.joined=set()
        self.rat=self.frames=self.http_ok=0
        self.epoch=0
        self.clock=time.monotonic
        self.last_time=-1e10
        self.sig=self.current=self.text=self.error=self.ocr_error=''
        self.hp='尚未收到血条'
        self.history=deque(maxlen=30)
        self.commands=deque(maxlen=64)
        self.engine=DirectorEngine()
        self.ocr=RapidOcrWorker()
        self.ready=False
        self.jobs=asyncio.Queue(1)
        self.listeners={}
        self.live={}
        self.sessions={}
        self.codes={}
        self.paircode=''
        self.expire=self.tries=self.beat=0
        self.received=deque()
        self.clients_ip=self.mod_ip=''
        self.mod_seen=0
        self.mod_state={}
        self.mod_key=None
        self.mod_level=None
        self.mod_generation=0
        self.ocr_hp='尚未收到血条'
        self.mod_decisions={}
        self.mod_lock=asyncio.Lock()
        self.requested={}
        self.applying=asyncio.Lock()
        self.voting=asyncio.Lock()
        self.admin_port=0 if isolated else 8766

    def clear_pending(self):
        self.pending_since=None
        self.best=None
        self.previous_sig=None

    @property
    def epoch(self):
        return self._epoch

    @epoch.setter
    def epoch(self,value):
        self._epoch=value
        self.clear_pending()
        self.current=''
        self.current_options=[]
        self.current_candidate=None

    def make_ticket(self):
        k=secrets.token_urlsafe(32)
        self.codes={k:time.monotonic()+60}
        return f'http://127.0.0.1:{self.admin_port}/#{k}'

    async def start(self):
        self.loop=asyncio.get_running_loop()
        self.admin,self.admin_port=await self.site(self.manage,'127.0.0.1',self.admin_port,None)
        self.origin=f'http://127.0.0.1:{self.admin_port}'
        self.worker=asyncio.create_task(self.consume())
        await self.apply()

    async def site(self,handler,ip,port,ctx):
        app=web.Application(middlewares=[errors],client_max_size=4*1024**2 if handler==self.ingest else 65536)
        app.router.add_route('*','/{rest:.*}',handler)
        runner=web.AppRunner(app,access_log=None,shutdown_timeout=1,keepalive_timeout=8,auto_decompress=False)
        await runner.setup()
        try:
            await web.TCPSite(runner,ip,port,ssl_context=ctx).start()
        except Exception:
            await runner.cleanup()
            raise
        return runner,runner.addresses[0][1]

    async def bind(self,key,ip,port):
        requested=(ip,port)
        if self.isolated:
            ip,port='127.0.0.1',0
        if key=='irc_port':
            listener=await asyncio.start_server(self.irc,ip,port,limit=16384)
            port=listener.sockets[0].getsockname()[1]
        else:
            handler=self.ingest if key=='ingest_port' else self.game_api
            listener,port=await self.site(handler,ip,port,None if key=='mod_port' else self.tls)
        self.listeners[key]=listener
        self.live[key]=(ip,port)
        self.requested[key]=requested

    async def unbind(self,key):
        item=self.listeners.pop(key,None)
        self.live.pop(key,None)
        self.requested.pop(key,None)
        if not item:
            return
        if key!='irc_port':
            await item.cleanup()
        else:
            item.close()
            if key=='irc_port':
                for w in list(self.clients):
                    w.close()
            await item.wait_closed()

    async def apply(self):
        cfg=self.db.cfg
        self.error=''
        for k in NET[1:]:
            old=self.requested.get(k)
            if old==(cfg['bind_ip'],cfg[k]):
                continue
            await self.unbind(k)
            try:
                await self.bind(k,cfg['bind_ip'],cfg[k])
            except OSError as e:
                self.error+=f"{k} 绑定失败 {e}。"
                if old:
                    try:
                        await self.bind(k,*old)
                    except OSError:
                        self.error+='旧端口也不可用。'

    async def close(self):
        self.epoch+=1
        self.worker.cancel()
        await asyncio.gather(self.worker,return_exceptions=True)
        await self.admin.cleanup()
        for k in list(self.listeners):
            await self.unbind(k)
        await asyncio.to_thread(self.ocr.close)

    @property
    def mod_active(self):
        return self.mod_seen>0 and self.clock()-self.mod_seen<15

    def telemetry(self):
        state=self.mod_state if self.mod_active else {}
        age=self.clock()-self.beat if self.beat else None
        return dict(data_source='mod' if self.mod_active else 'ocr' if age is not None and age<15 else 'idle',
                    mod_age=round(self.clock()-self.mod_seen,2) if self.mod_seen else None,
                    map_info=state.get('map',{}),combat_info=state.get('combat',{}),
                    players=state.get('players',[]),templates_count=len(TEMPLATES))

    async def game_api(self,r):
        if r.method=='GET' and r.path in ('/helix/users','/helix/streams'):
            if not r.secure and not private(r.remote):
                raise web.HTTPForbidden()
            self.http_ok+=1
            response=web.Response(body=BODY,content_type='application/json')
            response.force_close()  # legacy raw TLS clients read until EOF
            return response
        if not private(r.remote) or r.headers.get('Origin'):
            raise web.HTTPForbidden()
        settings={k:self.db.cfg[k] for k in ('multi_target_threshold','mod_broadcast')}
        if r.method=='GET' and r.path=='/api/v2/mod/ping':
            port=self.live.get('irc_port',(None,self.db.cfg['irc_port']))[1]
            return web.json_response(dict(ok=True,boot_id=self.boot,irc_port=port,**settings))
        if r.method!='POST' or r.path!='/api/v2/mod/state':
            raise web.HTTPNotFound()
        data=await asyncio.wait_for(body(r),4)
        result=await self.mod_report(data,r.remote)
        return web.json_response(dict(ok=True,config=settings,**result))

    def mod_options(self,vote):
        raw=vote.get('options') or vote.get('tags') or []
        if not isinstance(raw,list) or not 1<=len(raw)<=len(TAGS):
            raise ValueError('options')
        opts=[]
        for i,value in enumerate(raw):
            if isinstance(value,str):
                value={'tag':value} if value.upper().lstrip('#') in 'ABCDEFGH' and len(value.lstrip('#'))==1 else {'template_id':value}
            tag=str(value.get('tag',TAGS[i])).upper()
            if not tag.startswith('#'):
                tag='#'+tag
            if tag not in TAGS or any(o.tag==tag for o in opts):
                raise ValueError('tag')
            opts.append(mod_option(value,tag,self.db.index))
        event=vote.get('shared_event') or vote.get('shared_template_id') or vote.get('event_template_id')
        if not event and vote.get('template_id'):
            event=vote
        if not event and opts[0].multiple_choice and all(o.template_id==opts[0].template_id for o in opts):
            event=vars(opts[0])
        shared=mod_option(event,'EVENT',self.db.index) if event else None
        if shared and (shared.multiple_choice or vote.get('multiple_choice') is True):
            shared.multiple_choice=True
            opts=[VoteOption(o.tag,'') for o in opts]
        return opts,shared

    def reset_mod_votes(self):
        self.mod_generation+=1
        self.mod_decisions.clear()
        self.mod_key=None
        self.epoch+=1

    async def mod_report(self,data,remote):
        """mutitwitch sends {map,combat,players,vote:{activated,vote_key,options,shared_event?}}.

        Use one stable player_id per player. A shared event has hero tags as
        options; otherwise each option carries its own template_id and metadata.
        Repost the same key for retries. The key is scoped to a map / IRC join.
        """
        state=battle.snapshot(data)
        vote=data.get('vote') or {}
        key=vote.get('vote_key',data.get('vote_key'))
        keep=state['map']['in_keep']
        active=not keep and vote.get('activated') is True and bool(vote.get('options') or vote.get('tags'))
        if not keep and not state['players'] and not active and not (data.get('map') or data.get('combat') or 'vote' in data):
            raise ValueError('empty snapshot')
        if active:
            if type(key) not in (int,str) or not 1<=len(str(key).strip())<=128:
                raise ValueError('vote_key')
            opts,shared=self.mod_options(vote)
        level=state['map'].get('level_key')
        if keep or (level and self.mod_level and level!=self.mod_level) or (self.mod_ip and self.mod_ip!=remote):
            self.reset_mod_votes()
        if level:
            self.mod_level=level
        if not self.mod_active:
            self.epoch+=1
            while not self.jobs.empty():
                self.jobs.get_nowait()
        self.mod_seen=self.clock()
        self.mod_ip=remote
        self.mod_state=dict(state,vote=vote)
        self.mod_key=key if active else None
        self.hp=battle.hp_summary(state['players']) or '等待玩家数据'
        if not active:
            return {}
        epoch,generation=self.epoch,self.mod_generation
        async with self.mod_lock:
            if generation!=self.mod_generation:
                return {}
            if key in self.mod_decisions:
                return dict(decision=self.mod_decisions[key])
            def allowed():
                return (self.mod_active and self.mod_key==key and self.mod_ip==remote and self.epoch==epoch
                        and self.db.cfg['enabled'] and self.clock()-self.last_time>=min(2,self.db.cfg['vote_cooldown_sec']))
            if not allowed():
                return {}
            hp=battle.hp_stats(state['players'])
            start=self.clock()
            sig='|'.join(o.tag+':'+o.text for o in opts)
            if shared:
                sig='EVENT:'+shared.text+'|'+sig
            item=Candidate(opts,sig,hp,start,epoch,shared.text if shared else '',
                           shared.score if shared else 0,shared.kind if shared else 'neutral')
            self.current,self.current_options,self.current_candidate=sig,opts,item
            d=await self.run_engine(opts,hp,state,shared)
            async with self.voting:
                if not allowed():
                    return {}
                event=shared or next(o for o in opts if o.tag==d.choice)
                names='、'.join(d.target_player_names)
                message=f"{d.choice} {event.text or event.template_id}"+(' → '+names if names else '')
                if event.category=='deus_level' and event.dynamic_score is not None:
                    coins=battle.average_coins(state['players'])
                    balance=f' · 人均硬币 {coins:.0f}' if coins is not None else ''
                    message=f"{message[:60]} [动态 {event.dynamic_score:+.1f}{balance} · {event.node_summary}]"
                message+=' '+d.comment
                result=dict(vote_key=key,choice=d.choice,source=d.source,reason=d.reason,comment=d.comment,
                            target_player_ids=d.target_player_ids,target_player_names=d.target_player_names,
                            target_count=d.target_count,template_id=event.template_id,
                            broadcast_text=' '.join(message.split())[:240] if self.db.cfg['mod_broadcast'] else '')
                extra=dict(data_source='mod',map_name=state['map']['name'],**result)
                await self._send(d.choice,d.source,d.reason+' '+d.comment,sig,opts,item,extra)
                if self.mod_generation!=generation:
                    return {}
                if shared:
                    self.engine._record_outcome(shared.tag,[shared])
                    self.engine.last_choice=d.choice
                self.mod_decisions[key]=result
                if len(self.mod_decisions)>128:
                    self.mod_decisions.pop(next(iter(self.mod_decisions)))
                return dict(decision=result)

    async def irc(self,r,w):
        if len(self.clients)>=8:
            w.close()
            return
        self.clients[w]='#rat'
        try:
            while line:=await r.readline():
                msg=line.decode('utf8','ignore').strip()
                if msg.upper().startswith('PING'):
                    w.write(('PONG'+msg[4:]+'\r\n').encode())
                    await asyncio.wait_for(w.drain(),2)
                elif m:=re.match(r'JOIN\s+(#[A-Za-z0-9_]{1,64})',msg,re.I):
                    self.clients[w]=m[1]
                    self.joined.add(w)
                    self.reset_mod_votes()
        except (OSError,ValueError,TimeoutError):
            pass
        finally:
            self.epoch+=1
            self.clients.pop(w,None)
            self.joined.discard(w)
            w.close()

    def targets(self):
        peer=self.mod_ip if self.mod_active else self.clients_ip
        return [(w,c) for w,c in self.clients.items() if not w.is_closing() and
                (not peer or w.get_extra_info('peername')[0]==peer)]

    async def vote(self,tag,source,reason,sig,options=None,candidate=None):
        async with self.voting:
            return await self._send(tag,source,reason,sig,options,candidate)

    async def _send(self,tag,source,reason,sig,options,candidate,extra=None):
        if tag not in TAGS:
            raise ValueError()
        details=options if options is not None else self.current_options
        event=candidate or self.current_candidate
        self.epoch+=1
        targets=self.targets()
        if not targets and not extra:
            return 0
        self.last_time=self.clock()
        self.sig=sig
        sent=0
        for w,c in targets:
            try:
                for _ in range(self.db.cfg['vote_repeat']):
                    n=self.rat
                    self.rat=(n+1)%51
                    w.write(f':Rat{n}!rat{n}@user.tmi.twitch.tv PRIVMSG {c} :{tag}\r\n'.encode())
                await asyncio.wait_for(w.drain(),1)
                sent+=1
            except (TimeoutError,OSError):
                w.close()
        if (sent or extra) and options:
            self.engine._record_outcome(tag,options)
        record=dict(time=time.strftime('%H:%M:%S'),choice=tag,source=source,reason=reason,
                    data_source='ocr' if details else 'idle',event_title=event.event_title if event else '',
                    event_score=event.event_score if event else 0,event_kind=event.event_kind if event else 'neutral',
                    options=[dict(tag=o.tag,text=o.text,score=o.score,kind=o.kind,
                                  **({'template_id':o.template_id} if o.template_id else {}),
                                  **({'category':o.category} if o.category else {}),
                                  **({'dynamic_score':o.dynamic_score} if o.category=='deus_level' and o.dynamic_score is not None else {}),
                                  **({'node_summary':o.node_summary} if o.node_summary else {})) for o in details],
                    delivered=sent,revision=self.db.doc['revision'])
        if extra:
            record.update(extra)
        self.history.appendleft(record)
        return sent

    def options(self,lines,text,img_w=0,img_h=0):
        return self.frame_options(lines,text,img_w,img_h)[0]

    def frame_options(self,lines,text,img_w=0,img_h=0):
        options,title=parse_vote_frame(lines,text,img_w,img_h)
        return ([classify_option(o.tag,o.text,*self.db.index) for o in options],
                classify_option('EVENT',title,*self.db.index))

    def allowed(self,candidate):
        c=self.db.cfg
        now=self.clock()
        delta=now-self.last_time
        cooldown=c['vote_cooldown_sec']
        return (not self.mod_active and candidate.epoch==self.epoch and now-candidate.start<8 and
                c['enabled'] and bool(self.targets()) and delta>=cooldown and
                not (delta<max(cooldown*3,40) and self.sig and duplicate(candidate.sig,self.sig)))

    def deadline(self):
        if self.best is None:
            return None
        return self.pending_since + (1.2 if self.best.complete else 2.2)

    async def decide(self,lines,text,hp,start,epoch,img_w=0,img_h=0):
        if self.mod_active or epoch!=self.epoch:
            return
        self.text=text[:1500]
        opts,event=self.frame_options(lines,text,img_w,img_h)
        if len(opts)<self.db.cfg['min_options']:
            self.previous_sig=None
            if not self.db.cfg['enabled'] or not self.targets() or self.clock()-self.last_time<self.db.cfg['vote_cooldown_sec']:
                self.clear_pending()
            return
        sig='|'.join(o.tag+':'+o.text for o in opts)
        if event.text:
            sig='EVENT:'+event.text+'|'+sig
        item=Candidate(opts,sig,hp,start,epoch,event.text,event.score,event.kind)
        self.current_candidate=item
        self.current,self.current_options=sig,opts
        if not self.allowed(item):
            # A dropped title may resemble the previous round's blank slots.
            # Do not discard an already eligible, differently titled candidate.
            if (self.best and self.best.event_title and not item.event_title
                    and not any(o.text for o in opts) and self.allowed(self.best)):
                self.previous_sig=None
                if self.clock()>=self.deadline():
                    await self.commit_candidate(self.best)
                return
            self.clear_pending()
            return
        now=self.clock()
        if self.best is None:
            self.pending_since=now
        if self.best is None or item.quality>=self.best.quality:
            self.best=item
        stable=item.complete and sig==self.previous_sig
        self.previous_sig=sig
        if stable:
            if item.event_title and item.event_title==self.best.event_title:
                item=self.best
            await self.commit_candidate(item)
        elif now>=self.deadline():
            await self.commit_candidate(self.best)

    async def commit_candidate(self,item):
        self.clear_pending()
        if not self.allowed(item):
            return
        opts,hp=item.options,item.hp
        shared=VoteOption('EVENT',item.event_title,item.event_score,item.event_kind) if item.event_title else None
        d=await self.run_engine(opts,hp,shared=shared)
        if self.allowed(item) and not self.voting.locked():
            await self.vote(d.choice,d.source,d.reason+' '+d.comment,item.sig,opts,item)

    async def run_engine(self,opts,hp,state=None,shared=None):
        c=self.db.cfg
        key=self.db.doc['secret']
        llm={}
        if c['llm_enabled'] and key and (state or any(o.text for o in opts)):
            try:
                llm=dict(enabled=True,model=c['model'],api_key=reveal(key).decode(),
                         timeout_sec=c['timeout_sec'],base_url=c['base_url'])
            except Exception:
                self.error='模型密钥不可用，已回退本地决策'
        self.engine.decision_mode=c['decision_mode']
        self.engine.multi_target_threshold=c['multi_target_threshold']
        engine=self.engine.fork(c['personality'],llm,speech_templates=c['speech_templates'])
        try:
            return await asyncio.wait_for(asyncio.to_thread(engine.decide,opts,hp,state,shared),min(5,c['timeout_sec']))
        except TimeoutError:
            fallback=self.engine.fork(c['personality'],speech_templates=c['speech_templates'])
            return fallback.decide(opts,hp,state,shared)

    async def consume(self):
        while True:
            try:
                if not self.ready:
                    await asyncio.to_thread(self.ocr.start)
                    self.ready=True
                    self.ocr_error=''
                # Keep OCR and timeouts on one consumer. A static HUD may never
                # trigger a second PNG, so the deadline must also wake an idle queue.
                deadline=self.deadline()
                if deadline is None:
                    job=await self.jobs.get()
                else:
                    try:
                        job=await asyncio.wait_for(self.jobs.get(),max(0,deadline-self.clock()))
                    except TimeoutError:
                        if self.best is not None:
                            await self.commit_candidate(self.best)
                        continue
                png,hp,start,epoch=job
                if self.mod_active or time.monotonic()-start>8 or epoch!=self.epoch:
                    continue
                result=await asyncio.to_thread(self.ocr.recognize_bytes,png)
                if not result.get('ok'):
                    raise ValueError('识别失败')
                await self.decide(result['lines'],result['text'],hp,start,epoch,
                                  result.get('width',0),result.get('height',0))
            except Exception as e:
                self.clear_pending()
                self.ready=False
                self.ocr_error='OCR 暂停，正在重试 '+str(e)[:120]
                await asyncio.to_thread(self.ocr.close)
                await asyncio.sleep(5)

    def summary(self):
        return dict(boot_id=self.boot,session_id=self.session,seq=self.seq,
                    irc=[c for w,c in self.targets() if w in self.joined],
                    error=self.error or self.ocr_error,decision=self.history[0] if self.history else None)

    async def ingest(self,r):
        p,m=r.path,r.method
        now=time.monotonic()
        if m=='GET' and p=='/api/ca.crt':
            return web.Response(body=self.der,content_type='application/pkix-cert')
        if m=='POST' and p=='/api/v2/pair':
            data=await body(r)
            if self.expire<now or self.tries>=5 or not self.paircode:
                raise web.HTTPForbidden()
            self.tries+=1
            if not secrets.compare_digest(str(data.get('code','')),self.paircode):
                raise web.HTTPForbidden(reason='配对码不正确')
            token=secrets.token_urlsafe(32)
            self.db.change(lambda d:d.update(token=digest(token)))
            self.paircode=''
            self.epoch+=1
            self.session=secrets.token_hex(12)
            self.seq=-1
            self.clients_ip=r.remote
            return web.json_response(dict(token=token,**self.summary()))
        auth=r.headers.get('Authorization','')
        if not auth.startswith('Bearer ') or not secrets.compare_digest(digest(auth[7:]),self.db.doc['token']):
            raise web.HTTPUnauthorized(reason='请重新配对')
        if m=='GET' and p=='/api/v2/session':
            self.clients_ip=r.remote
            return web.json_response(self.summary())
        if m!='POST' or p!='/api/v2/frame':
            raise web.HTTPNotFound()
        while self.received and now-self.received[0]>1:
            self.received.popleft()
        if len(self.received)>=8:
            raise web.HTTPTooManyRequests()
        self.received.append(now)
        data=await body(r)
        seq=data['seq']
        if data['session_id']!=self.session or type(seq)!=int or seq<=self.seq:
            raise web.HTTPConflict()
        if self.mod_active:
            self.seq,self.beat=seq,self.clock()
            return web.json_response(self.summary(),status=202)
        if data.get('paused'):
            self.epoch+=1
        else:
            hp=data['hp_stats']
            bars=hp['bars']
            if not isinstance(bars,list) or not 1<=len(bars)<=16 or not all(type(b['ratio']) in (int,float) and 0<=b['ratio']<=1 and type(b['down'])==bool for b in bars):
                raise ValueError()
            self.hp=self.ocr_hp=summarize_hp(hp)[2]
            if data.get('image_b64'):
                if data.get('ext')!='.png':
                    raise ValueError()
                png=base64.b64decode(data['image_b64'],validate=True)
                checked_png(png)
                if self.jobs.full():
                    self.jobs.get_nowait()
                self.jobs.put_nowait((png,hp,now,self.epoch))
                self.frames+=1
        self.seq=seq
        self.beat=self.clock()
        return web.json_response(self.summary(),status=202)

    async def manage(self,r):
        m,p=r.method,r.path
        now=time.monotonic()
        if 'http://'+r.host!=self.origin or (m!='GET' and r.headers.get('Origin')!=self.origin):
            raise web.HTTPForbidden()
        if m=='GET' and p in ['/','/app.js','/app.css']:
            file=Path(__file__).with_name('index.html' if p=='/' else p[1:])
            return web.Response(text=file.read_text('utf8'),content_type={'/':'text/html','/app.js':'application/javascript','/app.css':'text/css'}[p])
        if m=='POST' and p=='/login':
            if self.codes.pop((await body(r)).get('ticket',''),0)<now:
                raise web.HTTPForbidden()
            session=secrets.token_urlsafe(32)
            self.sessions[session]=now+86400
            result=web.json_response({'ok':True})
            result.set_cookie('director',session,httponly=True,samesite='Strict')
            return result
        if self.sessions.get(r.cookies.get('director',''),0)<now or r.headers.get('X-Director')!='1':
            raise web.HTTPUnauthorized()
        if not p.startswith('/api/v2/'):
            raise web.HTTPNotFound()
        p=p[8:]
        d=self.db
        def ok(data,status=200):
            return web.json_response(dict(**data,revision=d.doc['revision']),status=status,headers={'ETag':f'"{d.doc["revision"]}"'})
        if m=='GET':
            if p=='status':
                return ok(dict(**self.summary(),**self.telemetry(),live=self.live,pin=self.pin,http=self.http_ok,language=self.ocr.language,
                               frames=self.frames,hp=self.hp if self.mod_active else self.ocr_hp,
                               text='' if self.mod_active else self.text,history=list(self.history),warning=d.warning,
                               paired=bool(d.doc['token']),age=round(self.clock()-self.beat) if self.beat else None))
            if p=='config':
                return ok(dict(config=d.cfg,has_key=bool(d.doc['secret']),live=self.live,
                               default_speech_templates=DEFAULT_SPEECH_TEMPLATES))
            if p=='templates':
                return ok(dict(items=[dict(template_id=k,**v) for k,v in TEMPLATES.items()]))
            if p=='keywords':
                terms=[t for t in d.doc['terms'].values() if r.query.get('q','').lower() in t['name'].lower()
                       and r.query.get('source',t['source'])==t['source']
                       and r.query.get('enabled',str(t['enabled']).lower())==str(t['enabled']).lower()]
                return ok(dict(items=terms,hidden=[BASE[k] for k in d.doc['hidden_builtin_ids'] if k in BASE]))
            if p.startswith('keywords/'):
                return ok(dict(item=d.doc['terms'][p.split('/')[1]]))
            raise web.HTTPNotFound()
        # Up to 4 × 50 × 120 Unicode characters, including JSON surrogate escapes.
        if (m,p) in (('PATCH','config'),('POST','speech/preview')):
            r=r.clone(client_max_size=320*1024)
        b=await body(r)
        if m=='POST':
            if p=='speech/preview':
                key=b['pool']
                pools=normalize_speech(DEFAULT_SPEECH_TEMPLATES | {key:b['lines']})
                ctx=dict(choice='#A',personality=d.cfg['personality'],map='正义堡垒',
                         event={'good':'医疗用品','bad':'失血','neutral':'神秘事件','deus':'远征山道'}[key])
                if key=='deus':
                    ctx.update(map='混沌荒原',node_summary='无诅咒 · +硬币 · 奖励：攻速',dynamic_score=2.4)
                elif key in ('good','bad'):
                    ctx['targets']='精灵、矮人'
                return ok(dict(comment=render_speech(key,pools,secrets.SystemRandom(),ctx)))
            if p=='pairings':
                self.paircode=f'{secrets.randbelow(10**8):08d}'
                self.expire=now+120
                self.tries=0
                return ok(dict(code=self.paircode))
            if p=='simulate':
                if b.get('send'):
                    raise ValueError()
                state=b.get('game_state')
                vote=b.get('vote') or (state or {}).get('vote') or b
                if vote.get('options') or vote.get('tags'):
                    opts,shared=self.mod_options(vote)
                else:
                    opts,title=self.frame_options(None,b['text'])
                    shared=title if title.text else None
                engine=DirectorEngine(d.cfg['personality'],decision_mode=d.cfg['decision_mode'],
                                      multi_target_threshold=d.cfg['multi_target_threshold'],
                                      speech_templates=d.cfg['speech_templates'])
                return ok(dict(decision=vars(engine.decide(opts,b.get('hp_stats'),state,shared))))
            if p=='keywords/preview':
                return ok(dict(result=d.terms('PATCH' if b.get('id') else 'POST',b.get('id'),b.get('draft',{}),b['text'])))
            if p=='vote':
                key=r.headers.get('Idempotency-Key')
                if key and key in self.commands:
                    raise web.HTTPConflict()
                if key:
                    self.commands.append(key)
                if not await self.vote(b['vote'],'manual','手动投票',self.current):
                    raise web.HTTPConflict(reason='游戏未连接或写入失败')
                return ok(dict(delivered=self.history[0]['delivered']))
        if not r.headers.get('If-Match'):
            raise web.HTTPPreconditionRequired()
        if r.headers['If-Match']!=f'"{d.doc["revision"]}"':
            raise web.HTTPPreconditionFailed(reason='版本已更新，请重新加载')
        result={}
        if p=='config' and m=='PATCH':
            d.config(b)
        elif p=='listeners/apply' and m=='POST' and b.get('ack_disconnect') is True:
            if self.applying.locked():
                raise web.HTTPConflict(reason='监听正在更新')
            async with self.applying:
                await self.apply()
        elif p=='llm/key' and m in ('PUT','DELETE'):
            d.change(lambda x:x.update(secret=protect(b['key'].encode()) if m=='PUT' else ''))
        elif p=='pairings/current' and m=='DELETE':
            d.change(lambda x:x.update(token=''))
            self.paircode=''
            self.clients_ip=''
        elif p=='keywords' and m=='POST':
            result['id']=d.terms(m,None,b)
        elif match:=re.fullmatch(r'keywords/([\w.-]+)(/reset)?',p):
            if match[2] and m=='POST':
                d.terms('reset',match[1],{})
            elif not match[2] and m in ('PATCH','DELETE'):
                d.terms(m,match[1],b)
            else:
                raise web.HTTPNotFound()
        else:
            raise web.HTTPNotFound()
        self.epoch+=1
        return ok(dict(**result,hot_applied=True,pending=[k for k in NET[1:] if self.requested.get(k)!=(d.cfg['bind_ip'],d.cfg[k])]),201 if 'id' in result else 200)
