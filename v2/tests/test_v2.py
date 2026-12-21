import asyncio, json, random, sys, os, hashlib, struct, subprocess, tempfile, time, unittest
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'server'))
from checks import smoke
from host import Host, duplicate, BODY
from state import identity,Store,BASE,OLD_BASE,legacy,reveal,save,compile_terms
from cryptography.hazmat.primitives import serialization as ser
from director import parse_vote_options, DirectorEngine, classify_option, EVENTS, EN_EVENTS
from cryptography import x509
from cryptography.x509.oid import ExtendedKeyUsageOID
from ocr_worker import RapidOcrWorker, make_lines
from checks import sample, horizontal_sample
from types import SimpleNamespace
from copy import deepcopy
import base64
from PIL import Image, ImageDraw, ImageFont
import io

class PendingTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.h=Host(Path(tmp.name),'127.0.0.1',True)
        self.h.db.config({'personality':'cruel'})
        self.now=100.0
        self.h.clock=lambda:self.now
        self.lines=[]
        class Writer:
            def write(_,msg): self.lines.append(msg)
            async def drain(_): pass
        self.h.targets=lambda:[(Writer(),'#game')]

    async def frame(self,text,elapsed,epoch=None):
        self.now=100+elapsed
        await self.h.decide(None,text,None,self.now,self.h.epoch if epoch is None else epoch)

    async def test_fade_in_then_stable(self):
        text='#A 子弹横飞\n#B 治疗'
        await self.frame('#A\n#B',0)
        await self.frame('#A\n#B',.12)
        await self.frame('#A 子弹\n#B',.25)
        await self.frame('#A 子弹\n#B 治',.40)
        await self.frame(text,.58)
        self.assertEqual(self.lines,[])
        self.assertEqual(self.h.last_time,-1e10)
        self.assertEqual(self.h.pending_since,100)
        await self.frame(text,.72)
        self.assertEqual(len(self.lines),1)
        self.assertTrue(self.lines[0].endswith(b'PRIVMSG #game :#A\r\n'))
        self.assertEqual(self.h.history[0]['options'],[
            dict(tag='#A',text='子弹横飞',score=-3,kind='bad'),
            dict(tag='#B',text='治疗',score=4,kind='good')])
        await self.frame(text,1.0)
        self.assertIsNone(self.h.pending_since)
        self.assertEqual(len(self.lines),1)

    async def test_complete_timeout_best(self):
        await self.frame('#A 只有左边识别到很多很多文字\n#B',0)
        await self.frame('#A 恐怖触手\n#B 治疗药水',.4)
        await self.frame('#A 触手\n#B 治疗',1.19)
        self.assertFalse(self.lines)
        await self.frame('#A 触\n#B 治',1.21)
        self.assertEqual([o['text'] for o in self.h.history[0]['options']],['恐怖触手','治疗药水'])

    async def test_partial_timeout(self):
        await self.frame('#A\n#B',0)
        await self.frame('#A 横冲直撞\n#B',.45)
        await self.frame('#A 横冲直撞\n#B',1.35)
        await self.frame('#A\n#B',2.19)
        self.assertFalse(self.lines)
        await self.frame('#A 横冲\n#B',2.21)
        self.assertEqual([o['text'] for o in self.h.history[0]['options']],['横冲直撞',''])

    async def test_icons_only_and_late_complete(self):
        await self.frame('#A\n#B\n#C',0)
        await self.frame('#A\n#B\n#C',2.19)
        self.assertFalse(self.lines)
        await self.frame('#A\n#B\n#C',2.21)
        self.assertEqual(len(self.lines),1)
        await self.frame('#A 治疗\n#B',50)
        await self.frame('#A 治疗\n#B 屏住呼吸',51.25)
        self.assertEqual(len(self.lines),2)
        self.assertEqual(self.h.history[0]['choice'],'#B')

    async def test_reset_epoch_cooldown_disable_disconnect_manual(self):
        text='#A 治疗\n#B 子弹横飞'
        await self.frame(text,0)
        self.h.epoch+=1
        self.assertIsNone(self.h.best)
        await self.frame(text,.1,epoch=0)
        self.assertIsNone(self.h.best)
        await self.frame(text,.2)
        self.h.db.config(dict(enabled=False))
        await self.frame(text,.3)
        self.assertIsNone(self.h.best)
        self.h.db.config(dict(enabled=True))
        await self.frame(text,.4)
        with patch.object(self.h,'targets',return_value=[]):
            await self.frame(text,.5)
        self.assertIsNone(self.h.best)
        await self.frame(text,.6)
        self.h.last_time=self.now
        await self.frame(text,.7)
        self.assertIsNone(self.h.best)
        self.assertFalse(self.lines)
        await self.frame(text,15)
        await self.h.vote('#A','manual','override',self.h.current)
        self.assertIsNone(self.h.best)
        self.assertEqual(self.h.history[0]['options'][1]['text'],'子弹横飞')
        await self.frame(text,17.5)
        self.assertEqual(len(self.lines),1)

    async def test_nonconsecutive_frames(self):
        text='#A 甲\n#B 乙'
        await self.frame(text,0)
        await self.frame('没有投票标签',.2)
        await self.frame(text,.3)
        self.assertFalse(self.lines)
        await self.frame(text,.5)
        self.assertEqual(len(self.lines),1)

    async def test_four_player_votes_advance_rng(self):
        # Pick a deterministic seed whose initial 4-choice draw is #D, mirroring the frozen-RNG bug.
        seed=next(s for s in range(200) if random.Random(s).choice(['#A','#B','#C','#D'])=='#D')
        self.h.engine.rng=random.Random(seed)
        self.h.db.config({'personality':'mischievous'})
        for idx in range(24):
            t=idx*60.0
            await self.frame('#A\n#B\n#C\n#D',t)
            await self.frame('#A\n#B\n#C\n#D',t+2.3)
        choices=[item['choice'] for item in self.h.history]
        self.assertEqual(len(choices),24)
        self.assertEqual(set(choices),{'#A','#B','#C','#D'})

    async def test_four_player_quality_keeps_all_tags_on_flicker(self):
        await self.frame('#A\n#B',0)
        await self.frame('#A\n#B\n#C\n#D',.4)
        await self.frame('#C\n#D',1.2)
        await self.frame('#C\n#D',2.25)
        self.assertEqual([o['tag'] for o in self.h.history[0]['options']],['#A','#B','#C','#D'])

class Tests(unittest.TestCase):
    def test_offline_engine(self):
        worker=RapidOcrWorker()
        self.addCleanup(worker.close)
        with patch('socket.socket.connect',side_effect=AssertionError('network')) as connect, \
             patch('requests.sessions.Session.request',side_effect=AssertionError('HTTP')) as http, \
             patch('tempfile.NamedTemporaryFile',side_effect=AssertionError('disk crop')):
            worker.start()
            e=worker.engine
            self.assertIsNone(e.text_cls)
            self.assertFalse(e.use_cls)
            self.assertEqual(worker.language,'RapidOCR (PP-OCRv6 CPU)')
            for model in [e.text_det,e.text_rec]:
                sess=model.session.session
                self.assertEqual(sess.get_providers(),['CPUExecutionProvider'])
                self.assertEqual(sess.get_session_options().intra_op_num_threads,4)
            self.assertGreater(len(e.text_rec.session.get_character_list()),10000)
            result=worker.recognize_bytes(horizontal_sample())
            self.assertIn('屏住呼吸',result['text'])
            self.assertIs(e,worker.engine)
            connect.assert_not_called()
            http.assert_not_called()

    def test_missing_model_fails_offline(self):
        with tempfile.TemporaryDirectory() as d,patch('ocr_worker.assets',return_value=Path(d)), \
             patch('requests.sessions.Session.request',side_effect=AssertionError('HTTP')) as http:
            with self.assertRaises(FileNotFoundError):
                RapidOcrWorker().start()
            http.assert_not_called()

    def test_memory_rgb_resize(self):
        worker=RapidOcrWorker()
        for original,target in [((1280,320),(1280,320)),((2048,512),(1280,320)),((800,216),(800,216))]:
            def fake(img,use_cls):
                self.assertFalse(use_cls)
                self.assertEqual(img.shape,(target[1],target[0],3))
                self.assertEqual(tuple(img[0,0]),(255,0,0))
                return SimpleNamespace(txts=None,word_results=())
            worker.engine=fake
            buf=io.BytesIO()
            Image.new('RGBA',original,(255,0,0,255)).save(buf,'PNG')
            result=worker.recognize_bytes(buf.getvalue())
            self.assertEqual((result['width'],result['height']),target)
            self.assertEqual(result['lines'],[])

    def test_fused_rapidocr_box(self):
        def word(t,x):
            return (t,.99,[[x+3,32],[x+29,28],[x+30,50],[x,52]])
        result=SimpleNamespace(txts=['#A 34 #B'],boxes=[[[106,32],[841,29],[849,55],[100,58]]],
            word_results=[(word('#',100),word('A',130),word('34',460),word('#B',815))])
        rows=make_lines(result)
        self.assertEqual((rows[0]['x'],rows[0]['cx'],rows[0]['y']),(100,474.5,29))
        rows.extend([dict(text='退却',cx=120,y=110),dict(text='反攻',cx=830,y=110)])
        self.assertEqual([o.text for o in parse_vote_options(rows,img_w=1024,img_h=288)],['退却','反攻'])
        result.txts=['#A34#B']
        result.word_results=(('',1.0,None),)
        opts=parse_vote_options(make_lines(result)+rows[1:],img_w=1024,img_h=288)
        self.assertEqual([o.text for o in opts],['退却','反攻'])

    def test_event_weights(self):
        self.assertEqual({k:len(v) for k,v in EN_EVENTS.items()},{-4:5,-3:21,-2:8,4:5,3:6,2:6})
        index=compile_terms(BASE)
        for name,weight in EVENTS.items():
            opt=classify_option('#A',name.upper(),*index)
            self.assertEqual((opt.score,opt.kind),(weight,'good' if weight>0 else 'bad'),name)
            self.assertEqual(len(opt.matched),1,name)
        for name,weight in [("’Eavy Metal",-3),('HEALING DRAUGHT',4),('potion of strength',2),
                            ('curse of anraheir',-3),('治疗药水',4),('恐怖触手',-4),('失血',-3)]:
            self.assertEqual(classify_option('#A',name,*index).score,weight)

    def test_merge_v2_without_tombstones(self):
        with tempfile.TemporaryDirectory() as d:
            folder=Path(d)
            s=Store(folder,'127.0.0.1')
            old=deepcopy(s.doc)
            old.pop('hidden_builtin_ids')
            old.update(revision=31,token='test-only',secret='opaque',terms=deepcopy(OLD_BASE))
            ids={t['name']:k for k,t in BASE.items()}
            old['terms'].pop(ids['hold your breath'])
            old['terms'][ids['失血']].update(weight=8,enabled=False,note='手动改过')
            old['terms'][ids['治疗']].update(name='特殊疗法')
            old['terms']['custom1']=dict(id='custom1',name='  GUNLINE ',polarity='good',
                                        weight=7,enabled=True,note='自定义',source='custom')
            save(s.path,old)
            new=Store(folder,'127.0.0.1')
            self.assertEqual(json.loads(s.backup.read_text('utf8')),old)
            self.assertEqual(new.doc['revision'],32)
            for k in ('token','secret','config'):
                self.assertEqual(new.doc[k],old[k])
            for k,v in old['terms'].items():
                self.assertEqual(new.doc['terms'][k],v)
            self.assertNotIn(ids['gunline'],new.doc['terms'])
            self.assertNotIn(ids['hold your breath'],new.doc['terms'])
            self.assertEqual(classify_option('#A','gunline',*new.index).score,7)
            self.assertIn(ids['闪耀长袍'],new.doc['terms'])
            self.assertEqual(new.doc,Store(folder,'127.0.0.1').doc)

    def test_hidden_reset_reopen(self):
        with tempfile.TemporaryDirectory() as d:
            folder=Path(d)
            s=Store(folder,'127.0.0.1')
            key=next(k for k,t in BASE.items() if t['name']=='treasure hunt')
            old=dict(s.doc,terms=deepcopy(OLD_BASE),hidden_builtin_ids=[key])
            save(s.path,old)
            s=Store(folder,'127.0.0.1')
            self.assertNotIn(key,s.doc['terms'])
            self.assertEqual(classify_option('#A','失血',*s.index).score,-3)
            s.terms('reset',key,{})
            s=Store(folder,'127.0.0.1')
            self.assertEqual(s.doc['terms'][key],BASE[key])
            s.terms('DELETE',key,{})
            self.assertNotIn(key,Store(folder,'127.0.0.1').doc['terms'])

    def test_merged_tags_and_columns(self):
        def word(text,x,width,y):
            return dict(text=text,x=x,width=width,y=y)
        row=dict(text='#A 34 #B',x=110,cx=512,y=20,words=[
            word('#A',110,40,20),word('34',490,42,24),word('#B',870,40,22)])
        labels=dict(text='子弹横飞 屏住呼吸',cx=512,y=100,words=[
            word('子',60,30,104),word('弹',92,30,101),word('横飞',125,60,102),
            word('屏住呼吸',800,140,98)])
        for tags in [row,dict(row,text='#A #B',words=[row['words'][0],row['words'][2]]),
                     dict(row,text='＃ A # B',words=[word('＃',110,20,20),word('A',130,20,20),
                                                       word('#',870,20,20),word('B',890,20,20)])]:
            opts=parse_vote_options([tags,labels],img_w=1024,img_h=288)
            self.assertEqual([(o.tag,o.text,o.score) for o in opts],
                             [('#A','子弹横飞',-3),('#B','屏住呼吸',-3)])

    def test_resolution_scaled_anchors(self):
        # 2560x1440 display, default 40% x 20% crop. Vertical jitter exceeds 36px.
        lines=[dict(text='#A',cx=210,y=22),dict(text='#B',cx=788,y=70),
               dict(text='治疗',cx=790,y=110),dict(text='横冲直撞',cx=211,y=125)]
        self.assertEqual([o.text for o in parse_vote_options(lines,img_w=1024,img_h=288)],
                         ['横冲直撞','治疗'])
        scaled=[dict(l,cx=l['cx']*2.5,y=l['y']*5) for l in lines]
        self.assertEqual([o.text for o in parse_vote_options(scaled,img_w=2560,img_h=1440)],
                         ['横冲直撞','治疗'])

    def test_worker_word_boxes(self):
        worker=RapidOcrWorker()
        self.addCleanup(worker.close)
        result=worker.recognize_bytes(base64.b64decode(sample()))
        self.assertEqual((result['width'],result['height']),(840,260))
        self.assertTrue(result['lines'])
        for line in result['lines']:
            self.assertTrue(line['words'])
            for w in line['words']:
                self.assertLessEqual(w['x'],w['cx'])
                self.assertAlmostEqual(w['x']+w['width']/2,w['cx'],delta=.15)

    def test_real_ocr_horizontal_1440p_crop(self):
        worker=RapidOcrWorker()
        self.addCleanup(worker.close)
        r=worker.recognize_bytes(horizontal_sample())
        opts=parse_vote_options(r['lines'],r['text'],r['width'],r['height'])
        self.assertEqual([(o.tag,o.text) for o in opts],[('#A','子弹横飞'),('#B','屏住呼吸')])

    def test_policies(self):
        options=parse_vote_options(None,"#A 召唤鼠巨魔\n#B 赐福治疗药水")
        for mode,want in [('merciful','#B'),('cruel','#A'),('chaos',None),('mischievous',None)]:
            result=DirectorEngine(mode,rng=random.Random(2)).decide(options,{'bars':[{'ratio':0.2,'down':True}]})
            self.assertIn(result.choice,[want] if want else ['#A','#B'])
        en=parse_vote_options(None,'#A A Rat Ogre spawns\n#B Healing draught for all')
        self.assertEqual([o.kind for o in en],['bad','good'])
        self.assertEqual([o.kind for o in parse_vote_options(None,'#A Bardin #B Kerillian #C Saltzpyre')],['neutral']*3)
        mc=parse_vote_options(None,'#A #B #C #D\n治疗药水')
        self.assertEqual([(o.tag,o.text,o.kind) for o in mc],[('#A','','neutral'),('#B','','neutral'),('#C','','neutral'),('#D','','neutral')])

    def test_horizontal(self):
        result=parse_vote_options([
            {'text':'#B','cx':530,'y':20},{'text':'#A','cx':100,'y':24},
            {'text':'治 疗 药 水','cx':501,'y':76},{'text':'15秒','cx':511,'y':65},
            {'text':'恐 怖 触 手','cx':120,'y':74}])
        self.assertEqual([(o.tag,o.text,o.kind) for o in result],[('#A','恐怖触手','bad'),('#B','治疗药水','good')])

    def test_duplicate(self):
        self.assertTrue(duplicate('a'*18+'b'*7,'a'*18+'c'*7))
        self.assertFalse(duplicate('a'*17+'b'*8,'a'*17+'c'*8))
        self.assertTrue(duplicate('abcdefg123','g.f.e.d.c.b.a'))
        self.assertFalse(duplicate('abcdefg123','fedcba'))
        self.assertTrue(duplicate('#A:恐怖触手|#B:补给','#B:补给恐怖|#A:触手。'))

    def test_identity(self):
        with tempfile.TemporaryDirectory() as d:
            a=identity(Path(d))
            b=identity(Path(d))
            self.assertEqual(a[1:],b[1:])
            c=x509.load_der_x509_certificate(a[1])
            c.verify_directly_issued_by(c)
            e=c.extensions.get_extension_for_class
            self.assertEqual(e(x509.BasicConstraints).value,x509.BasicConstraints(True,0))
            self.assertEqual(list(e(x509.SubjectAlternativeName).value),[x509.DNSName('api.twitch.tv')])
            self.assertEqual(list(e(x509.ExtendedKeyUsage).value),[ExtendedKeyUsageOID.SERVER_AUTH])
            self.assertIn('ENCRYPTED PRIVATE KEY',(Path(d)/'identity.json').read_text())

    def test_store_atomic(self):
        with tempfile.TemporaryDirectory() as d:
            s=Store(Path(d),'127.0.0.1')
            saved=s.doc
            with self.assertRaises(ValueError):s.config(dict(bind_ip="0.0.0.0"))
            with patch('state.os.replace',side_effect=OSError('disk full')):
                with self.assertRaises(OSError):s.config(dict(enabled=False))
            self.assertEqual(saved,s.doc)
            with self.assertRaises(FileExistsError):
                s.terms('POST',None,dict(name='恐 怖 触 手'))
            s.config(dict(enabled=False))
            self.assertFalse(Store(Path(d),'127.0.0.1').cfg['enabled'])
            k=next(iter(BASE))
            s.terms('DELETE',k,{})
            self.assertNotIn(k,Store(Path(d),'127.0.0.1').doc['terms'])
            s.terms('reset',k,{})
            self.assertEqual(len(BASE),len(s.doc['terms']))

    def test_migration_synthetic_only(self):
        with tempfile.TemporaryDirectory() as d:
            tmp=Path(d)
            _,der,pin=identity(tmp)
            doc=json.loads((tmp/'identity.json').read_text())
            key=ser.load_pem_private_key(doc['key'].encode(),password=reveal(doc['pw']))
            for file in ('server.pem','ca.crt'):
                (tmp/file).write_bytes(doc['cert'].encode())
            (tmp/'server.key').write_bytes(key.private_bytes(ser.Encoding.PEM,ser.PrivateFormat.TraditionalOpenSSL,ser.NoEncryption()))
            migration,actual=legacy(tmp)
            self.assertEqual(actual,pin)
            save(tmp/'identity.json',migration)
            self.assertEqual(identity(tmp)[1],der)

    def test_100_hot_changes(self):
        async def run():
            with tempfile.TemporaryDirectory() as d:
                h=Host(Path(d),'127.0.0.1',True)
                await h.bind('irc_port','127.0.0.1',0)
                try:
                    r,w=await asyncio.open_connection(*h.live['irc_port'])
                    w.write(b'JOIN #game\r\n')
                    k=next(iter(BASE))
                    for n in range(100):
                        if n%2:
                            h.db.config(dict(personality='cruel' if n%4==1 else 'merciful'))
                        else:
                            h.db.terms('PATCH',k,{'enabled':bool(n%4)})
                        w.write(b'PING :test\r\n')
                        self.assertEqual(await asyncio.wait_for(r.readline(),2),b'PONG :test\r\n')
                    self.assertEqual(h.summary()['irc'],['#game'])
                    w.close()
                finally:
                    await h.unbind('irc_port')
        asyncio.run(run())

    def test_e2e(self):
        print(asyncio.run(asyncio.wait_for(smoke(),45)))

    def test_vote_window(self):
        async def run():
            with tempfile.TemporaryDirectory() as d:
                h=Host(Path(d),'127.0.0.1',True)
                h.db.config({'vote_cooldown_sec':20})
                text='#A 恐怖触手\n#B 治疗'
                h.sig='#A:恐怖触手|#B:治疗'
                h.targets=lambda:[True]
                votes=[]
                async def send(*args): votes.append(args)
                h.vote=send
                h.last_time=time.monotonic()-50
                await h.decide(None,text,None,time.monotonic(),0)
                self.assertEqual(votes,[])
                h.last_time=time.monotonic()-61
                await h.decide(None,text,None,time.monotonic(),0)
                self.assertEqual(votes,[])
                await h.decide(None,text,None,time.monotonic(),0)
                self.assertEqual(len(votes),1)
        asyncio.run(run())

class Packages(unittest.TestCase):
    def tool(self,name,args=None):
        exe=ROOT/'dist'/(name+'.exe')
        raw=exe.read_bytes()
        pe=struct.unpack_from('<I',raw,60)[0]
        self.assertEqual(struct.unpack_from('<H',raw,pe+24+68)[0],2)
        with tempfile.TemporaryDirectory() as d:
            result=Path(d)/'report.txt'
            command=[str(exe),'--self-test',str(result)] if not args else [str(exe),'--interop',str(result),*args]
            p=subprocess.run(command,cwd=d,timeout=70,check=False,creationflags=subprocess.CREATE_NO_WINDOW)
            text=result.read_text('utf8') if result.exists() else 'no report'
            print(name,len(raw),hashlib.sha256(raw).hexdigest(),text)
            self.assertEqual(p.returncode,0,text)
            self.assertTrue(text.startswith('PASS'))
    def test_server_exe(self):
        from PyInstaller.archive.readers import CArchiveReader
        archive=CArchiveReader(str(ROOT/'dist'/'DirectorServer.exe'))
        names={s.replace('\\','/') for s in archive.toc}
        self.assertEqual({n for n in names if n.endswith('.onnx')},
                         {'rapidocr/models/PP-OCRv6_det_small.onnx','rapidocr/models/PP-OCRv6_rec_small.onnx'})
        self.assertTrue({'rapidocr/config.yaml','rapidocr/default_models.yaml'}<=names)
        self.assertFalse(any('opencv_videoio_ffmpeg' in n for n in names))
        self.tool('DirectorServer')
    def test_client_exe(self):
        self.tool('DirectorClient')

    def test_interop(self):
        async def run():
            with tempfile.TemporaryDirectory() as d:
                h=Host(Path(d),'127.0.0.1',True)
                await h.start()
                try:
                    h.paircode='43216789'
                    h.expire=time.monotonic()+90
                    await asyncio.to_thread(self.tool,'DirectorClient',[str(h.live['ingest_port'][1]),h.pin,h.paircode])
                    self.assertEqual(h.seq,0)
                finally:
                    await h.close()
        asyncio.run(run())

if __name__=='__main__': unittest.main(verbosity=2)
