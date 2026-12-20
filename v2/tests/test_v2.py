import asyncio, json, random, sys, os, hashlib, struct, subprocess, tempfile, time, unittest
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'server'))
from checks import smoke
from host import Host, duplicate, BODY
from state import identity,Store,BASE,legacy,reveal,save
from cryptography.hazmat.primitives import serialization as ser
from director import parse_vote_options, DirectorEngine
from cryptography import x509
from cryptography.x509.oid import ExtendedKeyUsageOID
from ocr_worker import WindowsOcrWorker
from checks import sample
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

class Tests(unittest.TestCase):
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
        worker=WindowsOcrWorker()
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
        im=Image.new('RGB',(1024,288),(26,28,38))
        draw=ImageDraw.Draw(im)
        font=ImageFont.truetype('msyh.ttc',44)
        for x,y,text in [(180,25,'#A'),(490,25,'34'),(760,25,'#B'),
                         (130,120,'子弹横飞'),(710,120,'屏住呼吸')]:
            draw.text((x,y),text,font=font,fill='white')
        buf=io.BytesIO()
        im.save(buf,'PNG')
        worker=WindowsOcrWorker()
        self.addCleanup(worker.close)
        r=worker.recognize_bytes(buf.getvalue())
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
    def test_gui_exes(self):
        self.tool('DirectorServer')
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
