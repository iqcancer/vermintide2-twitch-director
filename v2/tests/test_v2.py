import asyncio, json, random, sys, os, hashlib, struct, subprocess, tempfile, time, unittest
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'server'))
from checks import smoke
from host import Host, duplicate, BODY
import aiohttp
import battle
from director import VoteOption, mod_option, DEFAULT_SPEECH_TEMPLATES, render_speech
from state import validate
from templates import TEMPLATES
from state import identity,Store,BASE,OLD_BASE,legacy,reveal,save,compile_terms
from cryptography.hazmat.primitives import serialization as ser
from director import parse_vote_frame, parse_vote_options, DirectorEngine, classify_option, EVENTS, EN_EVENTS, summarize_hp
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

    async def test_shared_title_best_history_and_fast_rounds(self):
        slots='#A #B #C #D\n#E #F #G #H'
        await self.frame(slots,0)
        await self.frame('治療藥水\n'+slots,.2)
        self.assertTrue(self.h.best.sig.startswith('EVENT:治疗药水|#A:'))
        await self.frame(slots,.5)
        self.assertEqual(self.h.best.event_title,'治疗药水')
        await self.frame(slots,2.3)
        first=self.h.history[0]
        self.assertEqual((first['event_title'],first['event_score'],first['event_kind']),('治疗药水',4,'good'))
        self.assertEqual([o['tag'] for o in first['options']],['#'+c for c in 'ABCDEFGH'])
        self.assertTrue(all(o['kind']=='neutral' and not o['score'] and not o['text'] for o in first['options']))
        for t in (3,4):
            await self.frame('速度药水\n'+slots,t)
        for t in (15,16):
            await self.frame('“治疗药水”\n'+slots,t)
        self.assertEqual(len(self.lines),1)
        for t in (17,17.2):
            await self.frame('速度药水\n'+slots,t)
        self.assertEqual(len(self.lines),2)
        self.assertEqual(self.h.history[0]['event_score'],2)
        await self.frame('拉诺德的烟花\n'+slots,30)
        await self.frame(slots,30.6)
        await self.frame(slots,31.3)
        self.assertEqual(len(self.lines),3)
        self.assertEqual(self.h.history[0]['event_score'],-2)
        self.assertFalse(duplicate("EVENT:potion of speed|#A:|#B:|#C:","EVENT:potion of strength|#A:|#B:|#C:"))
        self.assertTrue(duplicate("EVENT:速度藥水|#A:|#B:|#C:","EVENT:速度药水|#A:|#B:|#C:|#D:"))

    async def test_ocr_shared_event_speech(self):
        pools=DEFAULT_SPEECH_TEMPLATES | {'good':['救场 {event} {choice} {targets}']}
        self.h.db.config(dict(speech_templates=pools))
        for t in (0,.3):
            await self.frame('治疗药水\n#A #B #C #D',t)
        entry=self.h.history[0]
        self.assertIn('救场 治疗药水 '+entry['choice'],entry['reason'])

    async def test_shared_title_keeps_more_players(self):
        await self.frame('治疗药水\n#A #B #C #D\n#E #F #G #H',0)
        for t in (.3,.6):
            await self.frame('治疗药水\n#A #B #C #D',t)
        self.assertEqual(len(self.h.history[0]['options']),8)
        self.h.db.config({'min_options':8})
        with self.assertRaises(ValueError):
            self.h.db.config({'min_options':9})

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
    def test_shared_frame_geometry_noise_and_multiline(self):
        def line(t,y,x=500):
            return dict(text=t,y=y,cx=x)
        for n in (3,4,5,8):
            rows=[line('  “ 拉 諾 德 ',15),line('的 煙 花 ”',50),line('22秒',72)]
            rows.extend(line('#'+c,110+i//4*80,100+i%4*260) for i,c in enumerate('ABCDEFGH'[:n]))
            rows.append(line('| · !',210))
            opts,title=parse_vote_frame(rows[::-1],img_w=1024,img_h=288)
            self.assertEqual(title,'拉诺德的烟花')
            self.assertEqual([(o.tag,o.text,o.score) for o in opts],[('#'+c,'',0) for c in 'ABCDEFGH'[:n]])
            self.assertEqual(parse_vote_options(rows),opts)
        self.assertEqual(parse_vote_frame(None,'治疗药水\n#A34#B#C#D\n＃E #F #G #H').shared_title,'治疗药水')
        rows=[line('治疗药水',1),line('#A',70,100),line('#B',70),line('#C',70,900),line('闪耀武器',120,900)]
        opts,title=parse_vote_frame(rows)
        self.assertEqual((title,opts[-1].score),('',-2))
        self.assertFalse(parse_vote_frame(rows[:3]).shared_title)
        self.assertFalse(parse_vote_frame([line('治疗药水',45),*rows[1:4]]).shared_title)
        self.assertFalse(parse_vote_frame(None,'12\n#A #B #C').shared_title)

    def test_aliases_and_confirmed_titles(self):
        expected={'双生奸奇':-3,'信马由缰':3,'生命恢复':4,'战火杀戮':-3,'背后捅刀子':-3,
                  '啜饮灵魂':-3,'拉诺德的烟花':-2,'害虫赞歌':-3,'牛血觉醒':-4,'闪耀武器':-2,
                  '恐惧野蛮巨兽':3,'野蛮恐怖巨兽':3,'火焰和怒气':-4,'橫冲直撞':-4,'橫衝直撞':-4,'啜飲靈魂':-3,
                  '雙生奸奇':-3,'信馬由韁':3,'恐懼野蠻巨獸':3,"Ranald's Sparkling Gift":-2,
                  'Treasure Hut':2,'Savage Beast of Horros':3}
        for title,weight in expected.items():
            opt=classify_option('#A','" “ |· •「【'+title+'】」-”！')
            self.assertEqual(opt.score,weight,title)
        self.assertEqual(classify_option('#A',"'eavy metal").text,"'eavy metal")
        self.assertEqual(classify_option('#A','横冲直撞',[('" 橫冲直撞',6)],[]).score,6)

    def test_critical_strikes_alias_upgrade(self):
        template=TEMPLATES['twitch_vote_critical_strikes']
        self.assertEqual((template['zh_name'],template['default_score'],template['effect_zh']),
                         ('恐惧野蛮巨兽',3,'全队20秒必定暴击'))
        with tempfile.TemporaryDirectory() as tmp:
            folder=Path(tmp)
            store=Store(folder,'127.0.0.1')
            old=deepcopy(store.doc)
            alias=next(k for k,r in BASE.items() if r['name']=='野蛮恐怖巨兽')
            del old['terms'][alias]
            original=next(r for r in old['terms'].values() if r['name']=='恐惧野蛮巨兽')
            original['weight']=7
            save(store.path,old)
            upgraded=Store(folder,'127.0.0.1')
            for name,score in [('恐惧野蛮巨兽',7),('野蛮恐怖巨兽',3)]:
                self.assertEqual(classify_option('#A',name,*upgraded.index).score,score)
            upgraded.terms('DELETE',alias,{})
            self.assertNotIn(alias,Store(folder,'127.0.0.1').doc['terms'])

    def test_upgrade_real_spelling_collisions(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder=Path(tmp)
            s=Store(folder,'127.0.0.1')
            old=deepcopy(s.doc)
            ids={t['name']:k for k,t in BASE.items()}
            for name in ['牛血觉醒','拉诺德的烟花','恐惧野蛮巨兽','战火杀戮']:
                old['terms'].pop(ids[name])
            for i,name in enumerate(['橫冲直撞','" 橫冲直撞','牛血觉醒','" 牛血觉醒','拉诺德的烟花','「恐懼野蠻巨獸」']):
                key=f'user.{i}'
                old['terms'][key]=dict(id=key,name=name,source='custom',enabled=True,
                                       weight=5+i,polarity='good',note='原样保留')
            save(s.path,old)
            s=Store(folder,'127.0.0.1')
            self.assertFalse(s.warning)
            self.assertIn(ids['横冲直撞'],s.doc['terms'])
            self.assertIn(ids['战火杀戮'],s.doc['terms'])
            for key,t in old['terms'].items():
                self.assertEqual(s.doc['terms'][key],t)
            for name in ['牛血觉醒','拉诺德的烟花','恐惧野蛮巨兽']:
                self.assertNotIn(ids[name],s.doc['terms'])
            for name,score in [('横冲直撞',5),('" 牛血覺醒',7),('拉诺德的烟花',9),('恐惧野蛮巨兽',10)]:
                self.assertEqual(classify_option('#A',name,*s.index).score,score)
            self.assertEqual(Store(folder,'127.0.0.1').doc,s.doc)

    def test_btmp_thresholds_and_summary(self):
        opts=parse_vote_options(None,'#A 子弹横飞\n#B 治疗药水')
        for n in (1,4,5,6,8,16):
            hp=dict(bars=[dict(ratio=.8,down=i==0) for i in range(n)])
            avg,low,summary=summarize_hp(hp)
            self.assertAlmostEqual(avg,.8)
            self.assertEqual(low,1)
            self.assertTrue(summary.startswith(f'{n}人 均血80% (危1) | P1:倒/危' if n>4 else 'P1:倒/危'))
            self.assertIn(f'P{n}:',summary)
            for mode,limit,roll in [('merciful',max(1,n//4),.9),('mischievous',max(2,(n+1)//2),.2)]:
                for count in (limit-1,limit):
                    if count>n: continue
                    engine=DirectorEngine(mode)
                    hp['bars']=[dict(ratio=.8,down=i<count) for i in range(n)]
                    with patch.object(engine.rng,'random',return_value=roll):
                        self.assertEqual(engine.decide(opts,hp).choice,'#B' if count==limit else '#A')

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

def team(n=4):
    return [dict(player_id=f'id{i}',name=f'玩家{i}',profile_index=i%4+1,perm_hp_ratio=.95,
                 temp_hp_ratio=.05,slots={},buffs=[]) for i in range(n)]


def make_report(key='1',n=7):
    players=team(n)
    players[-1].update(perm_hp_ratio=.08,wounded=True)
    if n>1: players[-2].update(perm_hp_ratio=.15)
    return dict(players=players,map=dict(level_key='map1',display_name='正义堡垒',progress=.84,difficulty='天劫'),
                combat=dict(pacing_intensity=80,alive_bosses=['鼠巨魔'],active_mutators=['leash']),
                vote=dict(vote_key=key,activated=True,shared_event={'template_id':'twitch_give_first_aid_kit'},
                          options=[{'tag':'#'+c} for c in 'ABCD']))


class SpeechTests(unittest.TestCase):
    def test_migrate_missing_and_partial_pools(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)
            original=Store(path,'127.0.0.1')
            original.terms('DELETE',next(iter(BASE)),{})
            old=deepcopy(original.doc)
            del old['config']['speech_templates']
            for partial in (None,{'bad':['自定义'],'good':[]}):
                if partial is not None:
                    old['config']['speech_templates']=partial
                save(original.path,old)
                store=Store(path,'127.0.0.1')
                self.assertEqual(json.loads(store.backup.read_text('utf8')),old)
                self.assertEqual(store.doc['revision'],old['revision']+1)
                self.assertEqual(store.doc['hidden_builtin_ids'],old['hidden_builtin_ids'])
                self.assertEqual(store.cfg['speech_templates'],DEFAULT_SPEECH_TEMPLATES | (partial or {}))
                self.assertEqual(Store(path,'127.0.0.1').doc,store.doc)
                self.assertIsNot(store.cfg['speech_templates']['deus'],DEFAULT_SPEECH_TEMPLATES['deus'])

    def test_validation_and_atomic_normalization(self):
        with tempfile.TemporaryDirectory() as tmp:
            store=Store(Path(tmp),'127.0.0.1')
            pools=deepcopy(DEFAULT_SPEECH_TEMPLATES)
            pools.update(neutral=[],good=['  救场  ','','  '],bad=['坏'*120]*50)
            store.config({'speech_templates':pools})
            self.assertEqual(store.cfg['speech_templates']['good'],['救场'])
            self.assertEqual(store.cfg['speech_templates']['neutral'],[])
            stored=store.path.read_bytes()
            for invalid in [None,[],{},pools|{'typo':[]}]+[pools|{'good':v} for v in
                    ['string',[1],[False],['x'*121],['x']*51,['a\nb'],['x\t'],['\x00a']]]:
                with self.subTest(invalid=str(invalid)[:50]):
                    with self.assertRaises(ValueError):
                        validate(dict(store.cfg,speech_templates=invalid))
                    with self.assertRaises(ValueError):
                        store.config({'speech_templates':invalid})
                    self.assertEqual(store.path.read_bytes(),stored)

    def test_safe_single_pass_random_and_fallback(self):
        rng=random.Random(19)
        ctx=dict(event=r'猫\1 {choice}',choice='#A',map=None,foo='不应出现')
        line='{event}   {map} {foo} {event.__class__} {choice} {targets} {node_summary} {dynamic_score}'
        self.assertEqual(render_speech('good',{'good':[line]},rng,ctx),r'猫\1 {choice} {foo} {event.__class__} #A')
        self.assertEqual(render_speech('good',{'good':['{event}']},rng,{'event':'喵'*130}),'喵'*100)
        self.assertEqual({render_speech('good',{'good':[' ','甲','乙']},rng,{}) for _ in range(20)},{'甲','乙'})
        for key,defaults in DEFAULT_SPEECH_TEMPLATES.items():
            for pools in (None,{}, {key:[]},{key:['  ']}):
                self.assertIn(render_speech(key,pools,rng,{}),defaults)
        self.assertEqual(DEFAULT_SPEECH_TEMPLATES['deus'][0],'猫爪指路，出发喵！')

    def test_pools_and_final_targets(self):
        pools={'good':['好 {map} {event} {choice} {targets} {personality}'],
               'bad':['坏 {event}'],'neutral':['中 {choice}'],'deus':['路 {node_summary} {dynamic_score}']}
        engine=DirectorEngine('merciful',speech_templates=pools).fork()
        d=engine.decide([VoteOption('#'+x,'') for x in 'ABCD'],game_state=make_report(),
                        shared_event=mod_option('twitch_give_first_aid_kit','EVENT'))
        self.assertEqual(d.comment,'好 正义堡垒 医疗用品 #C 玩家6、玩家5 merciful')
        self.assertEqual(engine.decide([mod_option('twitch_spawn_rat_ogre','#B')]).comment,'坏 横冲直撞')
        self.assertEqual(engine.decide([VoteOption('#A','未知')]).comment,'中 #A')
        other=engine.fork(speech_templates={'neutral':['独立']})
        self.assertEqual(other.decide([VoteOption('#A','未知')]).comment,'独立')
        route=mod_option(dict(template_id='twitch_vote_deus_select_level_a',
                              deus_node={'terror_event_power_up':'attack_speed'}),'#A')
        d=engine.decide([route],game_state=make_report())
        self.assertEqual(d.comment,'路 无诅咒 · 奖励：攻速 +1.6')
        self.assertEqual(engine.decide([route]).comment,'路')

    def test_llm_comment_and_fallback(self):
        engine=DirectorEngine(llm_cfg=dict(enabled=True,api_key='fake',base_url='https://model.invalid',model='test'),
                              speech_templates={'neutral':['后备 {choice}']})
        opts=[VoteOption('#B','未知')]
        with patch('director.requests.post') as post:
            post.return_value.json.return_value={'choices':[{'message':{'content':'{"choice":"B","comment":"模型 {choice}"}'}}]}
            self.assertEqual(engine.decide(opts).comment,'模型 {choice}')
            post.side_effect=TimeoutError
            self.assertEqual(engine.decide(opts).comment,'后备 #B')

class SmartTests(unittest.TestCase):
    def test_template_catalog_and_cost(self):
        from collections import Counter
        self.assertEqual(len(TEMPLATES),50)
        self.assertEqual(Counter(v['category'] for v in TEMPLATES.values()),
            dict(buff=6,heal=3,debuff=5,item_med=2,item_pot=3,item_bomb=2,boss=5,special=8,
                 horde=1,elite=4,loot=1,mutator=10))
        self.assertEqual(sum(t['multiple_choice'] for t in TEMPLATES.values()),12)
        for key,t in TEMPLATES.items():
            o=classify_option('#A','错误翻译 治疗',template_id=key,native_cost=-999)
            self.assertEqual((o.score,o.native_cost,o.category,o.multiple_choice,o.slot_hint,o.effect),
                tuple(t[k] for k in ('default_score','native_cost','category','multiple_choice','slot_hint','effect_zh')))
            self.assertTrue(t['zh_name'] and t['en_name'] and t['effect_zh'])
        for cost,cat,expected in [(200,'boss',-3),(160,'boss',-4),(180,'elite',-3),(99,'',-2),
                                  (0,'',0),(-50,'',2),(-200,'',3)]:
            opt=classify_option('#A','',template_id='future_mod',native_cost=cost,category=cat)
            self.assertEqual(opt.score,expected)
        self.assertEqual(classify_option('#A','治疗药水',template_id='future',native_cost=-50).score,6)
        self.assertEqual(classify_option('#B','',template_id='twitch_vote_deus_select_level_23').category,'deus_level')

    def test_old_config_upgrade_id_override_and_collision(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)
            s=Store(path,'127.0.0.1')
            defaults=dict(decision_mode='smart',multi_target_threshold=7,mod_port=8767,mod_broadcast=True)
            key='twitch_spawn_rat_ogre'
            s.terms('POST',None,dict(name=key.upper(),polarity='good',weight=9,note='保留'))
            s.terms('DELETE',next(iter(BASE)),{})
            old=deepcopy(s.doc)
            for k,v in defaults.items():
                self.assertEqual(old['config'].pop(k),v)
            for port in (8765,8767):
                old['config']['ingest_port']=port
                save(s.path,old)
                s=Store(path,'127.0.0.1')
                self.assertEqual(json.loads(s.backup.read_text('utf8')),old)
                self.assertEqual(s.doc['terms'],old['terms'])
                self.assertEqual(s.doc['hidden_builtin_ids'],old['hidden_builtin_ids'])
                self.assertEqual(s.cfg,dict(old['config'],**(defaults|dict(mod_port=8768 if port==8767 else 8767))))
                self.assertEqual(Store(path,'127.0.0.1').doc,s.doc)
                self.assertEqual(mod_option(key,'#A',s.index).score,9)
            for k,v in [('mod_port',8766),('mod_port',8767),('mod_port',443),('mod_port',6667),('mod_port',65536),
                        ('decision_mode','x'),('multi_target_threshold',4),('multi_target_threshold',17),('mod_broadcast',1)]:
                with self.assertRaises(ValueError):
                    s.config({k:v})

    def test_timer_glue(self):
        for text in ('29#C','#C29','120#c','＃C42'):
            self.assertEqual([(o.tag,o.text) for o in parse_vote_options(None,text)],[('#C','')])
        for text in ('#A1','#A1alpha','v29#C','#C29abc','A#C'):
            self.assertFalse(parse_vote_options(None,text))
        opts=parse_vote_options([dict(text='29#C',cx=100,y=20),dict(text='#D',cx=700,y=20),
                                 dict(text='子弹横飞',cx=100,y=80)])
        self.assertEqual([(o.tag,o.score) for o in opts],[('#C',-3),('#D',0)])

    def test_engine_pacing_and_map_alias(self):
        for value,want in [(0,0),(.8,.8),(1,1),(80,.8),(100,1),(160,1),(1000,1)]:
            state=battle.snapshot(dict(map=dict(display_name='城堡'),combat=dict(pacing_intensity=value)))
            self.assertEqual(state['map']['name'],'城堡')
            self.assertEqual(state['combat']['pacing_intensity'],want)
            self.assertEqual(battle.snapshot(state),state)
        for invalid in (-1,1001,'80'):
            with self.assertRaises(ValueError):battle.pacing(invalid)

    def test_pressure_utilities_and_modes(self):
        options=[mod_option(t,'#'+c) for t,c in [('twitch_spawn_minotaur','A'),('twitch_health_regen','B')]]
        healthy=team()
        for p in healthy:
            p.update(perm_hp_ratio=1,ammo_ratio=1,slots=dict(healthkit='kit',potion='grimoire',grenade='bomb'))
        state=make_report(n=4)
        for p in state['players']:
            p.update(perm_hp_ratio=.05,temp_hp_ratio=.95,ammo_ratio=.1,wounded=True)
        state['combat'].update(has_horde=True,alive_specials_count=5,boss_event_running=True)
        safe=battle.Battle(dict(players=healthy))
        danger=battle.Battle(state)
        self.assertGreater(danger.pressure,.8)
        self.assertLess(safe.pressure,.15)
        self.assertGreater(battle.Battle(dict(players=state['players'])).pressure,.45)
        self.assertGreater(safe.utility(options[0])[0],danger.utility(options[0])[0])
        for tid in ('twitch_health_regen','twitch_vote_full_temp_hp','twitch_give_first_aid_kit',
                    'twitch_give_speed_boost_potion','twitch_give_frag_grenade_t1','twitch_no_overcharge_no_ammo_reloads'):
            o=mod_option(tid,'#A')
            self.assertGreater(danger.utility(o)[0],safe.utility(o)[0],tid)
        for tid in ('twitch_spawn_death_squad_storm_vermin','twitch_vote_activate_darkness'):
            o=mod_option(tid,'#A')
            self.assertLess(danger.utility(o)[0],safe.utility(o)[0])
        smart=DirectorEngine(rng=random.Random(1))
        result=smart.decide(options,game_state=state)
        self.assertEqual((result.source,result.choice),('smart','#B'))
        self.assertIn('正义堡垒',result.reason)
        self.assertEqual(DirectorEngine('cruel').decide(options,game_state=state).choice,'#A')
        self.assertEqual(DirectorEngine().decide(options,game_state={'players':healthy}).choice,'#A')
        self.assertEqual(DirectorEngine().decide(options).source,'rules')
        classic=DirectorEngine(decision_mode='classic',multi_target_threshold=12).fork()
        self.assertEqual(classic.multi_target_threshold,12)
        self.assertEqual(classic.decide(options,game_state=state).source,'rules')
        smart.bad_streak=2
        self.assertEqual(smart.decide(options,game_state={'players':healthy}).choice,'#B')

    def test_deus_routes_and_modifiers(self):
        opts=[mod_option(dict(template_id='twitch_vote_deus_select_level_'+c,deus_node=node),'#'+c)
              for c,node in [('A',dict(theme='nurgle',curse='lightning',level_type='arena',
                                      terror_event_power_up=True,minor_modifier_group=['elite','horde'])),
                             ('B',dict(shop_type='shrine'))]]
        self.assertEqual(opts[0].deus_node['minor_modifier_group'],['elite','horde'])
        for mode,choice in [('merciful','#B'),('cruel','#A'),('mischievous','#B')]:
            self.assertEqual(DirectorEngine(mode).decide(opts,game_state=make_report()).choice,choice)
        self.assertEqual(DirectorEngine().decide(opts,game_state={'players':team()}).choice,'#A')
        rng=DirectorEngine('chaos',rng=random.Random(4))
        self.assertEqual({rng.decide(opts,game_state=make_report()).choice for _ in range(25)},{'#A','#B'})

    def test_deus_native_modifiers_and_boons(self):
        scene=battle.Battle({'players':team()})
        def utility(**fields):
            return battle.evaluate_deus_node(dict(level_type='TRAVEL',**fields),scene)[0]
        base=utility()
        for name in ('increased_deus_soft_currency','increased_healing','increased_deus_potions',
                     'increased_grenades','increased_ammo'):
            self.assertGreater(utility(minor_modifier_group=[name]),base,name)
        for enemy in ('monsters','specials','elites','hordes','roamers'):
            self.assertGreater(utility(minor_modifier_group=['deus_less_'+enemy]),base)
            self.assertLess(utility(minor_modifier_group=['deus_more_'+enemy]),base)
        for reward in ('attack_speed','crit_chance','ability_cooldown_reduction','health','crit_boost',
                       'power_vs_large','movespeed','stamina','block_cost','fatigue_regen','push_block_arc'):
            self.assertGreater(utility(terror_event_power_up=reward),base,reward)
        self.assertGreater(utility(grant_random_power_up_count=2),utility(grant_random_power_up_count=1))
        self.assertGreater(utility(grant_random_power_up_count=1),base)
        self.assertGreater(utility(leads_to_shop=True),base)
        self.assertLess(utility(conflict_settings='deus_skaven_beastmen'),utility(conflict_settings='deus_skaven_chaos'))
        values=[battle.evaluate_deus_node({'level_type':k},scene)[0] for k in ('TRAVEL','SIGNATURE','ARENA')]
        self.assertGreater(values[0],values[1])
        self.assertGreater(values[1],values[2])

    def test_deus_curses_and_empathy(self):
        def curse(name,n=4,hp=1):
            ps=team(n)
            for p in ps:
                p.update(perm_hp_ratio=hp,temp_hp_ratio=0)
            return battle.evaluate_deus_node({'curse':'curse_'+name},battle.Battle({'players':ps}))
        for name in ('corrupted_flesh','rotten_miasma','skulking_sorcerer','change_of_tzeentch','bolt_of_change',
                     'egg_of_tzeentch','skulls_of_fury','khorne_champions','blood_storm','greed_pinata','empathy',
                     'abundance_of_life','shadow_homing_skulls','belakor_totems'):
            value,note=curse(name)
            self.assertNotIn('curse_',note)
            self.assertLess(value,0,name)
        self.assertLess(curse('empathy',8)[0],curse('empathy')[0]-3)
        self.assertIn('8人高危',curse('empathy',8)[1])
        self.assertGreater(curse('abundance_of_life',hp=.2)[0],0)
        self.assertGreater(curse('greed_pinata')[0],curse('khorne_champions')[0])

    def test_deus_shrines_balance_and_health(self):
        def shop(name,coins,hp=1,kit=''):
            state=dict(players=[dict(player_id='x',soft_currency=coins,perm_hp_ratio=hp,slots={'healthkit':kit})])
            return battle.evaluate_deus_node(dict(node_type='shop',level_type='SHOP',base_level=name),battle.Battle(state))
        for key,label in [('shop_strife','纷争'),('shop_harmony','和谐'),('shop_fortune','财富')]:
            score,note=shop(key,300)
            self.assertGreater(score,shop(key,0)[0])
            self.assertIn(label+'神龛',note)
        self.assertGreater(shop('shop_harmony',200,.2)[0],shop('shop_strife',200,.2)[0])
        self.assertGreater(shop('shop_harmony',200,.2)[0],shop('shop_harmony',200,.2,'kit')[0])
        self.assertGreater(shop('shop_harmony',200,.2)[0],shop('shop_harmony',200)[0])
        for invalid in (-1,True,1.2,'123'):
            with self.assertRaises(ValueError):
                battle.normalize_player({'player_id':'p','coins':invalid})

    def test_same_map_different_rolls_smart_and_classic(self):
        nodes=[dict(node_key='left',base_level='trial',node_type='ingame',level_type='TRAVEL',run_progress=.52,
                    terror_event_power_up='attack_speed',terror_event_power_up_rarity='rare',leads_to_shop=True,
                    conflict_settings='deus_skaven_chaos',grant_random_power_up_count=1),
               dict(node_key='right',base_level='trial',curse='curse_empathy')]
        opts=[mod_option(dict(text='同一地图',template_id='twitch_vote_deus_select_level_trial',deus_node=node),'#'+c)
              for node,c in zip(nodes,'AB')]
        self.assertEqual(opts[0].deus_node,nodes[0])
        for mode in ('smart','classic'):
            for personality,choice in [('merciful','#A'),('cruel','#B')]:
                engine=DirectorEngine(personality,decision_mode=mode)
                d=engine.decide(opts,game_state=make_report())
                self.assertEqual(d.choice,choice)
                self.assertIn(opts[choice=='#B'].node_summary,d.reason)
                self.assertGreater(d.options[0]['dynamic_score'],d.options[1]['dynamic_score'])
                self.assertIn('攻速',d.options[0]['node_summary'])
            opts[0].deus_node,opts[1].deus_node=opts[1].deus_node,opts[0].deus_node
            self.assertEqual(DirectorEngine('merciful',decision_mode=mode).decide(opts,game_state=make_report()).choice,'#B')
            opts[0].deus_node,opts[1].deus_node=opts[1].deus_node,opts[0].deus_node

    def pick(self,ps,tid='twitch_give_first_aid_kit',mode='merciful',threshold=7,model=None):
        engine=DirectorEngine(mode,model,random.Random(3),multi_target_threshold=threshold)
        return engine.decide([VoteOption('#'+c,'') for c in 'ABCD'],game_state=dict(players=ps),
                             shared_event=mod_option(tid,'EVENT'))

    def test_target_counts_and_hero_profiles(self):
        for n in (1,4,6,7,12,16):
            ps=make_report(n=n)['players']
            d=self.pick(ps)
            self.assertEqual(d.target_count,1 if n<7 else 2)
            self.assertEqual(d.target_player_ids,[p['player_id'] for p in ps[::-1][:d.target_count]])
            self.assertEqual(d.choice,'#'+chr(64+ps[-1]['profile_index']))
            self.assertEqual(d.target_player_names[0],ps[-1]['name'])
        ps=team(7)
        for p in ps:p['downed']=True
        self.assertEqual(self.pick(ps).target_count,2)
        ps[0]['downed']=False
        self.assertEqual(self.pick(ps).target_player_ids,['id0'])
        ps[1].update(profile_index=5,downed=False)
        self.assertEqual(self.pick(ps).target_count,1)
        self.assertEqual(self.pick(team(6),threshold=6).target_count,2)
        self.assertEqual(self.pick(team(7),threshold=10).target_count,1)
        self.assertEqual(len(set(self.pick(team(12),mode='chaos').target_player_ids)),2)

    def test_target_items_debuffs_and_buffs(self):
        ps=team()
        ps[0].update(perm_hp_ratio=.02,wounded=True,slots=dict(healthkit='tome',potion='grimoire',grenade='frag'))
        ps[1].update(perm_hp_ratio=.2,disabled=True)
        ps[2].update(perm_hp_ratio=.98,slots=dict(healthkit='kit',potion='speed',grenade='frag'))
        ps[3].update(perm_hp_ratio=1,role='tank')
        for tid in ('twitch_give_first_aid_kit','twitch_give_speed_boost_potion','twitch_give_frag_grenade_t1',
                    'twitch_vote_infinite_bombs'):
            self.assertEqual(self.pick(ps,tid).target_player_ids,['id1'])
        self.assertEqual(self.pick(ps,'twitch_vote_invincibility').target_player_ids,['id0'])
        ps[0]['buffs']=['twitch_vote_invincibility']
        self.assertEqual(self.pick(ps,'twitch_vote_invincibility').target_player_ids,['id1'])
        for tid in ('twitch_health_degen','twitch_vote_hemmoraghe','twitch_vote_activate_root'):
            self.assertEqual(self.pick(ps,tid,'cruel').target_player_ids,['id0'])
            self.assertEqual(self.pick(ps,tid).target_player_ids,['id3'])
        self.assertNotEqual(self.pick(ps,mode='cruel').target_player_ids,['id1'])

    def test_llm_context_targets_and_fallback(self):
        state=make_report()
        state['players'][0].update(buffs=['test_buff'],slots=dict(potion='grimoire'))
        opts=[VoteOption('#'+c,'') for c in 'ABCD']
        shared=mod_option('twitch_give_healing_draught','EVENT')
        cfg=dict(enabled=True,api_key='mock-secret',base_url='https://model.invalid',model='fake')
        def run(mode='smart'):
            return DirectorEngine('merciful',cfg,decision_mode=mode).decide(opts,game_state=state,shared_event=shared)
        with patch('director.requests.post') as post:
            def answer(ids,choice='#D'):
                data=dict(choice=choice,target_player_ids=ids,reason='模型',comment='喵')
                post.return_value.json.return_value={'choices':[{'message':{'content':json.dumps(data)}}]}
            answer(['id3','id2'])
            d=run()
            self.assertEqual((d.source,d.choice,d.target_player_ids),('llm','#D',['id3','id2']))
            prompt=json.loads(post.call_args.kwargs['json']['messages'][1]['content'])
            self.assertEqual(prompt['target_count'],2)
            self.assertEqual(prompt['map']['difficulty'],'天劫')
            self.assertEqual(prompt['combat']['alive_bosses'],['鼠巨魔'])
            self.assertEqual(prompt['players'][0]['buffs'],['test_buff'])
            self.assertTrue(prompt['shared_event']['effect'])
            self.assertNotIn('mock-secret',str(prompt))
            answer(['id2','id2','bogus'])
            d=run()
            self.assertEqual((d.choice,d.target_player_ids),('#C',['id2','id6']))
            answer(['id0'],'#Z')
            self.assertEqual(run().source,'smart')
            post.side_effect=TimeoutError
            self.assertEqual(run().source,'smart')
            self.assertEqual(run('classic').source,'rules')

    def test_mixed_events_never_vote_boss_when_giving_medical_item(self):
        state=make_report(n=4)
        state['players'][0].update(wounded=True,perm_hp_ratio=.01)
        options=[mod_option('twitch_spawn_chaos_spawn','#A'),mod_option('twitch_give_first_aid_kit','#B')]
        d=DirectorEngine('merciful').decide(options,game_state=state)
        self.assertEqual(d.choice,'#B')
        self.assertEqual(d.target_player_ids,['id1'])

    def test_llm_deus_node_context(self):
        opts=[mod_option(dict(template_id='twitch_vote_deus_select_level_x',
            deus_node={'minor_modifier_group':['ambush','horde'],'curse':'danger'}),'#A'),VoteOption('#B','其他')]
        with patch('director.requests.post') as post:
            post.return_value.json.return_value={'choices':[{'message':{'content':'{"choice":"#B"}'}}]}
            engine=DirectorEngine(llm_cfg=dict(enabled=True,api_key='mock',base_url='https://model.invalid',model='mock'))
            state=make_report()
            state['players'][0]['soft_currency']=120
            self.assertEqual(engine.decide(opts,game_state=state).source,'llm')
            prompt=json.loads(post.call_args.kwargs['json']['messages'][1]['content'])
            self.assertEqual(prompt['players'][0]['coins'],120)
            self.assertEqual(prompt['average_coins'],120)
            self.assertIn('诅咒',prompt['options'][0]['node_summary'])
            self.assertLess(prompt['options'][0]['dynamic_score'],0)
            self.assertEqual(prompt['options'][0]['deus_node']['minor_modifier_group'],['ambush','horde'])

class ModTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        folder=tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.h=h=Host(Path(folder.name),'127.0.0.1',True)
        self.now=100.
        h.clock=lambda:self.now
        # No GPU, worker or game. Inspect the queue before and after takeover.
        async def idle():
            await asyncio.Event().wait()
        h.consume=idle
        await h.start()
        self.addAsyncCleanup(h.close)
        self.session=aiohttp.ClientSession(cookie_jar=aiohttp.CookieJar(unsafe=True))
        self.addAsyncCleanup(self.session.close)
        self.http='http://127.0.0.1:'+str(h.live['mod_port'][1])
        self.https='https://127.0.0.1:'+str(h.live['api_port'][1])
        self.ingest='https://127.0.0.1:'+str(h.live['ingest_port'][1])
        self.pin=aiohttp.Fingerprint(bytes.fromhex(h.pin))
        self.headers={'Origin':h.origin,'X-Director':'1'}
        async with self.session.post(h.origin+'/login',headers=self.headers,json={'ticket':h.make_ticket().split('#')[1]}) as res:
            self.assertEqual(res.status,200)

    async def report(self,body,secure=False,status=200):
        base=self.https if secure else self.http
        async with self.session.post(base+'/api/v2/mod/state',json=body,ssl=self.pin if secure else True) as res:
            self.assertEqual(res.status,status,await res.text())
            return await res.json()

    async def test_speech_hot_patch_mod_and_simulation(self):
        h=self.h
        url=h.origin+'/api/v2/'
        before=deepcopy(h.db.cfg)
        live=h.live.copy()
        async with self.session.get(url+'config',headers=self.headers) as res:
            config=await res.json()
            self.assertEqual(config['default_speech_templates'],DEFAULT_SPEECH_TEMPLATES)
        async def change(pools,expected=200):
            headers=self.headers|{'If-Match':f'"{h.db.doc["revision"]}"'}
            async with self.session.patch(url+'config',headers=headers,json={'speech_templates':pools}) as response:
                self.assertEqual(response.status,expected,await response.text())
                if expected==200:
                    self.assertEqual((await response.json())['pending'],[])
        await change({'good':[]},422)
        self.assertEqual(h.db.doc['revision'],config['revision'])
        await change({k:['猫'*120]*50 for k in DEFAULT_SPEECH_TEMPLATES})
        opts=[dict(template_id='twitch_health_regen'),dict(template_id='twitch_add_speed_potion_buff')]
        for key in ('首轮','次轮'):
            pools=DEFAULT_SPEECH_TEMPLATES|{'good':[key+' {choice} {targets}']}
            await change(pools)
            self.assertEqual(h.db.cfg,before|{'speech_templates':pools})
            self.assertEqual(h.live,live)
            report=make_report(key)
            async with self.session.post(url+'simulate',headers=self.headers,json={'game_state':report}) as res:
                simulated=(await res.json())['decision']
            self.assertTrue(simulated['comment'].startswith(key+' '))
            self.assertIn('、'.join(simulated['target_player_names']),simulated['comment'])
            report['vote']=dict(vote_key=key,activated=True,options=opts)
            self.now+=3
            decision=(await self.report(report))['decision']
            self.assertEqual(decision['comment'],key+' '+decision['choice'])
            self.assertIn(decision['comment'],decision['broadcast_text'])
            self.assertEqual(h.history[0]['comment'],decision['comment'])
        self.now+=3
        multi=(await self.report(make_report('点名')))['decision']
        self.assertEqual(multi['comment'],'次轮 '+multi['choice']+' '+'、'.join(multi['target_player_names']))
        self.assertEqual(len(h.history),3)

    async def test_deus_history_broadcast_and_coins(self):
        self.h.db.config({'personality':'merciful'})
        players=team(2)
        players[0]['coins']=0
        players[1]['soft_currency']=200
        options=[dict(template_id='twitch_vote_deus_select_level_trial',text='同一张图',deus_node=n) for n in
                 [dict(terror_event_power_up='attack_speed',minor_modifier_group=['increased_deus_soft_currency','deus_more_roamers']),
                  dict(curse='curse_rotten_miasma')]]
        result=await self.report(dict(players=players,map=dict(level_key='dlc_morris_map'),
                                 vote=dict(activated=True,vote_key=42,options=options)))
        message=result['decision']['broadcast_text']
        self.assertLessEqual(len(message),240)
        self.assertIn('人均硬币 100',message)
        self.assertEqual([p['coins'] for p in self.h.telemetry()['players']],[0,200])
        a,b=self.h.history[0]['options']
        self.assertEqual(a['category'],'deus_level')
        self.assertEqual(a['score'],0)
        self.assertGreater(a['dynamic_score'],0)
        self.assertLess(b['dynamic_score'],0)
        self.assertIn(a['node_summary'],message)
        self.assertIn('+硬币/+游荡',message)
        self.assertIn('攻速',message)
        self.assertIn('瘴气',b['node_summary'])

    async def test_dual_path_ocr_takeover_and_idle_recovery(self):
        h=self.h
        self.assertEqual(h.telemetry()['data_source'],'idle')
        h.paircode='12345678'
        h.expire=time.monotonic()+60
        async with self.session.post(self.ingest+'/api/v2/pair',ssl=self.pin,json=dict(code=h.paircode)) as res:
            token=(await res.json())['token']
        async def frame(seq):
            data=dict(seq=seq,session_id=h.session,hp_stats=dict(bars=[dict(ratio=.75,down=False)]*4),
                      image_b64=sample(),ext='.png')
            async with self.session.post(self.ingest+'/api/v2/frame',ssl=self.pin,json=data,
                                         headers={'Authorization':'Bearer '+token}) as res:
                self.assertEqual(res.status,202)
        await frame(1)
        self.assertEqual(h.jobs.qsize(),1)
        h.pending_since=self.now
        report=make_report()
        a,b=await asyncio.gather(self.report(report),self.report(report,True))
        self.assertEqual(a,b)
        self.assertTrue(h.mod_active)
        self.assertEqual(a['config'],dict(multi_target_threshold=7,mod_broadcast=True))
        self.assertEqual(a['decision']['target_player_ids'],['id6','id5'])
        self.assertEqual(a['decision']['choice'],'#C')
        self.assertIn('玩家6',a['decision']['broadcast_text'])
        self.assertEqual(len(h.history),1)
        self.assertEqual(h.history[0]['delivered'],0)
        self.assertEqual(h.history[0]['template_id'],'twitch_give_first_aid_kit')
        self.assertIsNone(h.pending_since)
        self.assertTrue(h.jobs.empty())
        self.now+=14.99
        await frame(2)
        self.assertTrue(h.jobs.empty())
        self.assertIn('黑白血',h.hp)
        async with self.session.get(h.origin+'/api/v2/status',headers=self.headers) as res:
            status=await res.json()
            self.assertEqual(status['data_source'],'mod')
            self.assertEqual(status['map_info']['name'],'正义堡垒')
            self.assertEqual(status['combat_info']['pacing_intensity'],.8)
            self.assertEqual(len(status['players']),7)
        self.now=115
        await frame(3)
        self.assertEqual(h.telemetry()['data_source'],'ocr')
        self.assertEqual(h.jobs.qsize(),1)
        self.assertIn('P1:75%',h.hp)
        async with self.session.post(h.origin+'/api/v2/simulate',json={'game_state':report},headers=self.headers) as res:
            self.assertEqual((await res.json())['decision']['target_count'],2)
        self.assertEqual(len(h.history),1)

    async def test_reused_key_map_keep_join_and_two_second_cooldown(self):
        h=self.h
        h.db.config(dict(vote_cooldown_sec=100,mod_broadcast=False))
        report=make_report(1)
        a=await self.report(report)
        self.assertEqual(a['decision']['vote_key'],1)
        self.assertEqual(a['decision']['broadcast_text'],'')
        report['vote']['vote_key']=2
        self.now+=1.9
        self.assertNotIn('decision',await self.report(report))
        self.now+=.1
        self.assertIn('decision',await self.report(report))
        self.assertEqual(len(h.mod_decisions),2)
        report['map']['level_key']='map2'
        report['vote']['vote_key']=1
        self.now+=2
        await self.report(report)
        self.assertEqual(len(h.mod_decisions),1)
        self.assertEqual(len(h.history),3)
        await self.report(dict(in_keep=True,players=[]))
        self.assertFalse(h.mod_decisions)
        self.now+=2
        await self.report(report)
        self.assertEqual(len(h.history),4)
        ir,w=await asyncio.open_connection(*h.live['irc_port'])
        try:
            w.write(b'JOIN #restart\r\nPING :new\r\n')
            self.assertEqual(await asyncio.wait_for(ir.readline(),2),b'PONG :new\r\n')
            self.assertFalse(h.mod_decisions)
            self.now+=2
            await self.report(report,True)
            self.assertIn(b'PRIVMSG #restart :#C',await asyncio.wait_for(ir.readline(),2))
            self.assertEqual(len(h.history),5)
            h.db.config(dict(enabled=False))
            self.now+=3
            self.assertNotIn('decision',await self.report(make_report('off')))
        finally:
            w.close()
            await w.wait_closed()

    async def test_new_map_during_llm_never_replays_old_choice(self):
        start,finish=asyncio.Event(),asyncio.Event()
        original=self.h.run_engine
        async def delayed(*args):
            start.set()
            await finish.wait()
            return await original(*args)
        with patch.object(self.h,'run_engine',delayed):
            old=asyncio.create_task(self.report(make_report(1)))
            await asyncio.wait_for(start.wait(),3)
            await self.report(dict(map=dict(level_key='new'),players=team()))
            finish.set()
            self.assertNotIn('decision',await old)
        self.assertFalse(self.h.history)
        report=make_report(1)
        report['map']['level_key']='new'
        self.assertIn('decision',await self.report(report))

    async def test_input_limits_and_simulation(self):
        h=self.h
        for invalid in [dict(players=team(17)),dict(players=[team()[0]]*2),{},
                        dict(players=team(),vote=dict(activated=True,options=['#A'])),
                        dict(vote=dict(activated=True,vote_key='x',options=['#A','#A'])),
                        dict(vote=dict(activated=True,vote_key='x',options=[dict(tag='#Z')]))]:
            await self.report(invalid,status=422)
        with patch('host.private',return_value=False):
            await self.report(make_report(),status=403)
        self.assertFalse(h.mod_active)
        self.assertFalse(h.history)
        async with self.session.post(h.origin+'/api/v2/simulate',headers=self.headers,
                json=dict(text='#A 治疗药水\n#B 子弹横飞',game_state=make_report()|{'vote':None})) as res:
            self.assertEqual((await res.json())['decision']['choice'],'#A')
        async with self.session.patch(h.origin+'/api/v2/config',headers=self.headers|{'If-Match':f'"{h.db.doc["revision"]}"'},
                json=dict(mod_port=8877)) as res:
            self.assertEqual((await res.json())['pending'],['mod_port'])
        old=h.live.copy()
        await h.apply()
        self.assertEqual([h.live[k] for k in old if k!='mod_port'],[old[k] for k in old if k!='mod_port'])
        self.assertFalse(h.history)

class Packages(unittest.TestCase):
    def tool(self,name,args=None):
        exe=ROOT/'dist'/(name+'.exe')
        raw=exe.read_bytes()
        pe=struct.unpack_from('<I',raw,60)[0]
        self.assertEqual(struct.unpack_from('<H',raw,pe+24+68)[0],2)
        with tempfile.TemporaryDirectory() as d:
            result=Path(d)/'report.txt'
            # Never launch a production path or reuse its data while the live host runs.
            exe=Path(d)/exe.name
            exe.write_bytes(raw)
            command=[str(exe),'--self-test',str(result)] if not args else [str(exe),'--interop',str(result),*args]
            env=dict(os.environ,LOCALAPPDATA=d,APPDATA=d,TEMP=d,TMP=d,DOTNET_BUNDLE_EXTRACT_BASE_DIR=d)
            p=subprocess.run(command,cwd=d,env=env,timeout=70,check=False,creationflags=subprocess.CREATE_NO_WINDOW)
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
                    self.assertEqual(h.seq,4)
                    self.assertTrue(h.hp.startswith('16人 均血85% (危0)'))
                    self.assertIn('P16:85%',h.hp)
                finally:
                    await h.close()
        asyncio.run(run())

if __name__=='__main__': unittest.main(verbosity=2)
