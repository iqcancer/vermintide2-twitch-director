import asyncio, json, sys, tempfile, aiohttp
from pathlib import Path
from playwright.async_api import async_playwright, expect
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'server'))
from host import Host

async def main():
    with tempfile.TemporaryDirectory() as tmp:
        h=Host(Path(tmp),'127.0.0.1',True)
        await h.start()
        ir,w=await asyncio.open_connection(*h.live['irc_port'])
        w.write(b'JOIN #demo\r\n')
        try:
            async with async_playwright() as pw:
                browser=await pw.chromium.launch(channel='chrome',headless=True,args=['--mute-audio','--disable-background-networking','--no-proxy-server'])
                page=await browser.new_page()
                page.set_default_timeout(6000)
                errors=[]
                page.on('pageerror',lambda e:errors.append(str(e)))
                page.on('dialog',lambda dialog:dialog.accept())
                await page.goto(h.make_ticket())
                await expect(page.locator('#signal')).to_contain_text('#demo')
                await page.click('#pair')
                await expect(page.locator('#code')).to_have_text(h.paircode)
                await page.click('#words')
                await page.fill('#name','测试滚石')
                await page.select_option('#polarity','bad')
                await page.fill('#weight','5')
                await page.fill('#test','危险的测试滚石')
                await page.click('#preview')
                await expect(page.locator('#result')).to_contain_text('-5')
                await page.click('#save')
                await page.fill('#filter','测试滚石')
                row=page.locator('.row')
                await expect(row).to_have_count(1)
                await row.get_by_text('禁用').click()
                await expect(row).to_contain_text('启用')
                await row.get_by_text('删除').click()
                await expect(row).to_have_count(0)
                await page.click('#prefs')
                await page.select_option('#cfgpersonality','merciful')
                await page.click('#config')
                await expect(page.locator('#notice')).to_contain_text('保存')
                assert h.db.cfg['personality']=='merciful'
                await page.click('#dash')
                await h.decide(None,'#A 子弹横飞\n#B 治疗',None,h.clock(),h.epoch)
                await page.get_by_text('#D',exact=True).click()
                assert b'PRIVMSG #demo :#D' in await asyncio.wait_for(ir.readline(),2)
                await expect(page.locator('#log')).to_contain_text('#A 子弹横飞(-3) | #B 治疗(+4)')
                assert h.best is None
                await h.decide(None,'#A 月下牧歌\n#B 尖牙小队\n#C',None,h.clock(),h.epoch)
                await page.get_by_text('#E',exact=True).click()
                assert b'PRIVMSG #demo :#E' in await asyncio.wait_for(ir.readline(),2)
                await expect(page.locator('#log .collect')).to_have_count(4)
                for name,label,weight in [('月下牧歌','+有利',3),('尖牙小队','+不利',-3)]:
                    opt=page.locator('#log span').filter(has_text=name)
                    await opt.get_by_role('button',name=label).click()
                    await expect(opt).to_contain_text('已收录')
                    await expect(page.locator('#notice')).to_contain_text(name)
                    assert h.options(None,'#A '+name)[0].score==weight
                    term=next(t for t in h.db.doc['terms'].values() if t['name']==name)
                    assert term['enabled'] and term['weight']==3 and term['note']=='现场快速收编'
                slots='#A #B #C #D\n#E #F #G #H'
                for name,score in [('拉诺德的烟花',-2),('落星夜曲',0)]:
                    await h.decide(None,name+'\n'+slots,None,h.clock(),h.epoch)
                    await page.locator('#votes').get_by_text('#H',exact=True).click()
                    assert b'PRIVMSG #demo :#H' in await asyncio.wait_for(ir.readline(),2)
                    event=page.locator('#log .event').filter(has_text=name)
                    await expect(event).to_contain_text(f'事件 {name}({score})')
                    await expect(event.locator('button')).to_have_count(0 if score else 2)
                await event.get_by_role('button',name='+有利').click()
                await expect(event).to_contain_text('已收录')
                await h.decide(None,'落星夜曲\n'+slots,None,h.clock(),h.epoch)
                await page.locator('#votes').get_by_text('#F',exact=True).click()
                assert b'PRIVMSG #demo :#F' in await asyncio.wait_for(ir.readline(),2)
                await expect(page.locator('#log .event').first).to_contain_text('事件 落星夜曲(+3)')
                assert all(o['score']==0 for o in h.history[0]['options'])
                w.write(b'PING :after-collect\r\n')
                assert await asyncio.wait_for(ir.readline(),2)==b'PONG :after-collect\r\n'
                await page.click('#words')
                await page.fill('#filter','现场快速收编')
                await expect(row).to_have_count(3)
                await page.click('#templates summary')
                await expect(page.locator('#templateList>div')).to_have_count(50)
                await page.fill('#templateFilter','twitch_spawn_rat_ogre')
                await expect(page.locator('#templateList>div')).to_have_count(1)
                await page.locator('#templateList button').click()
                await expect(page.locator('#name')).to_have_value('twitch_spawn_rat_ogre')
                await page.fill('#weight','8')
                await page.click('#preview')
                await expect(page.locator('#result')).to_contain_text('-8')
                await page.click('#save')
                await expect(page.locator('#templateList button')).to_have_text('编辑覆盖')
                await page.click('#prefs')
                await page.select_option('#cfgdecision_mode','classic')
                await page.fill('#cfgmulti_target_threshold','6')
                await page.uncheck('#cfgmod_broadcast')
                await page.fill('#cfgmod_port','8877')
                await page.click('#config')
                await expect(page.locator('#notice')).to_contain_text('mod_port')
                assert h.db.cfg['decision_mode']=='classic' and not h.db.cfg['mod_broadcast']
                await page.select_option('#cfgdecision_mode','smart')
                await page.check('#cfgmod_broadcast')
                await page.fill('#cfgmod_port','8767')
                await page.click('#config')
                await expect(page.locator('#notice')).to_contain_text('保存')
                await page.click('#dash')
                url='http://127.0.0.1:'+str(h.live['mod_port'][1])
                await expect(page.locator('#modAddress')).to_contain_text(url)
                h.last_time-=60
                team=[dict(player_id=str(i),name='玩家'+str(i),profile_index=i%4+1,perm_hp_ratio=.1+i*.05,
                           temp_hp_ratio=.2,wounded=i<2,slots=dict(grenade='火焰弹'),buffs=['暴击强化']) for i in range(6)]
                report=dict(players=team,map=dict(name='荒原营地',difficulty='天劫',progress=.85,grimoires=1,tomes=2),
                    combat=dict(alive_bosses=['鼠巨魔'],has_horde=True,active_mutators=['leash'],alive_specials_count=3),
                    vote=dict(vote_key='ui-1',activated=True,template_id='twitch_give_healing_draught',
                              options=['#A','#B','#C','#D']))
                async with aiohttp.ClientSession() as client:
                    async with client.post(url+'/api/v2/mod/state',json=report) as response:
                        assert response.status==200 and (await response.json())['decision']['target_count']==2
                await expect(page.locator('#source')).to_contain_text('Mod 直读')
                await expect(page.locator('#mapInfo')).to_contain_text('荒原营地')
                await expect(page.locator('#combatInfo')).to_contain_text('鼠巨魔')
                await expect(page.locator('.player')).to_have_count(6)
                for label in ('黑白血','火焰弹','暴击强化','白 20%'):
                    await expect(page.locator('.player').first).to_contain_text(label)
                await expect(page.locator('#log')).to_contain_text('目标：玩家0、玩家1（选2人）')
                await expect(page.locator('#log')).to_contain_text('twitch_give_healing_draught')
                assert b'PRIVMSG #demo :#A' in await asyncio.wait_for(ir.readline(),2)
                # A previously collected name and an unknown one are both routes.
                h.last_time-=60
                team[0]['coins'],team[1]['soft_currency']=0,185
                routes=[dict(text='落星夜曲',template_id='twitch_vote_deus_select_level_a',
                             deus_node=dict(terror_event_power_up='attack_speed',
                                            minor_modifier_group=['increased_deus_soft_currency','deus_more_roamers'])),
                        dict(text='未收录的荒原',template_id='twitch_vote_deus_select_level_b',
                             deus_node=dict(curse='curse_empathy'))]
                report=dict(players=team,map=dict(level_key='dlc_morris_map',is_deus=True),
                            vote=dict(vote_key='ui-2',activated=True,options=routes))
                async with aiohttp.ClientSession() as client:
                    async with client.post(url+'/api/v2/mod/state',json=report) as response:
                        assert response.status==200 and (await response.json())['decision']['choice']=='#A'
                await expect(page.locator('.player').first).to_contain_text('朝圣硬币 0')
                await expect(page.locator('.player').nth(1)).to_contain_text('朝圣硬币 185')
                route=page.locator('#log .decision').first
                for label in ('落星夜曲 [动态 +','未收录的荒原 [动态 -','+硬币/+游荡','奖励：攻速','伤害分摊'):
                    await expect(route).to_contain_text(label)
                await expect(route.locator('button')).to_have_count(0)
                await expect(route).not_to_contain_text('已收录')
                # Older history can have only a template ID, or only a category.
                h.history[0]['options'][0].pop('category')
                h.history[0]['options'][1].pop('template_id')
                h.history[0]['options'][1]['text']='旧版地图'
                await expect(route).to_contain_text('旧版地图 [动态 -')
                await expect(route.locator('button')).to_have_count(0)
                await expect(route).not_to_contain_text('已收录')
                assert b'PRIVMSG #demo :#A' in await asyncio.wait_for(ir.readline(),2)
                h.mod_seen-=16
                await expect(page.locator('#players .player')).to_have_count(0)
                await page.click('#prefs')
                defaults=h.db.cfg['speech_templates']
                revision=h.db.doc['revision']
                # A draft in either card must survive saving the other card.
                await page.fill('#speech-good','  {event} 给 {targets}  \n\n')
                await page.fill('#speech-bad','小心 {choice}')
                await page.fill('#speech-neutral','   ')
                await page.fill('#speech-deus','{map} {node_summary} {dynamic_score} {foo}')
                await page.click('#previewSpeech')
                output=page.locator('#speechPreview')
                await expect(output).to_have_text('混沌荒原 无诅咒 · +硬币 · 奖励：攻速 +2.4 {foo}')
                await page.select_option('#speechPool','good')
                await page.click('#previewSpeech')
                await expect(output).to_have_text('医疗用品 给 精灵、矮人')
                await page.select_option('#speechPool','neutral')
                async with page.expect_response('**/api/v2/speech/preview') as response:
                    await page.click('#previewSpeech')
                await expect(output).to_have_text((await (await response.value).json())['comment'])
                assert await output.inner_text() in defaults['neutral']
                assert revision==h.db.doc['revision']
                async with page.expect_request(lambda r:r.method=='PATCH' and r.url.endswith('/config')) as req:
                    await page.click('#config')
                assert 'speech_templates' not in (await req.value).post_data_json
                await expect(page.locator('#notice')).to_contain_text('已保存')
                await expect(page.locator('#speech-bad')).to_have_value('小心 {choice}')
                await page.fill('#cfgmod_port','8877')
                async with page.expect_request(lambda r:r.method=='PATCH' and r.url.endswith('/config')) as req:
                    await page.click('#saveSpeech')
                await expect(output).to_contain_text('台词模板已保存')
                pools=dict(good=['{event} 给 {targets}'],bad=['小心 {choice}'],neutral=[],
                           deus=['{map} {node_summary} {dynamic_score} {foo}'])
                assert (await req.value).post_data_json=={'speech_templates':pools}
                assert json.loads(h.db.path.read_text('utf8'))['config']['speech_templates']==pools
                assert h.db.cfg['mod_port']==8767
                await expect(page.locator('#cfgmod_port')).to_have_value('8877')
                await page.reload()
                await page.click('#prefs')
                for key,lines in pools.items():
                    await expect(page.locator('#speech-'+key)).to_have_value('\n'.join(lines))
                await page.click('#resetSpeech')
                await expect(output).to_contain_text('点击「保存台词模板」后生效')
                for key,lines in defaults.items():
                    await expect(page.locator('#speech-'+key)).to_have_value('\n'.join(lines))
                assert h.db.cfg['speech_templates']==pools
                await page.click('#saveSpeech')
                await expect(output).to_contain_text('台词模板已保存')
                assert h.db.cfg['speech_templates']==defaults
                w.write(b'PING :speech\r\n')
                assert await asyncio.wait_for(ir.readline(),2)==b'PONG :speech\r\n'
                # Source installations serve new assets even before Python restarts.
                async def previous_config(route):
                    response=await route.fetch()
                    data=await response.json()
                    del data['default_speech_templates'],data['config']['speech_templates']
                    await route.fulfill(response=response,json=data)
                await page.route('**/api/v2/config',previous_config)
                await page.reload()
                await page.click('#prefs')
                await expect(page.locator('#cfgpersonality')).to_have_value('merciful')
                await expect(page.locator('#speech')).to_be_hidden()
                await expect(page.locator('#signal')).to_contain_text('#demo')
                assert not errors,errors
                await browser.close()
                print('PASS Chrome UI: login, pair, preview, CRUD, config, scores, quick add +3 / -3, same IRC socket, Mod telemetry, multi-target, templates, settings, Deus scores / coins / no collection, speech preview / patch / reload / defaults')
        finally:
            w.close()
            await h.close()

asyncio.run(main())
