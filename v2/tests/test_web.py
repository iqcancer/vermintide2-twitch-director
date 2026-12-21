import asyncio, sys, tempfile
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
                w.write(b'PING :after-collect\r\n')
                assert await asyncio.wait_for(ir.readline(),2)==b'PONG :after-collect\r\n'
                await page.click('#words')
                await page.fill('#filter','现场快速收编')
                await expect(row).to_have_count(2)
                assert not errors,errors
                await browser.close()
                print('PASS Chrome UI: login, pair, preview, CRUD, config, scores, quick add +3 / -3, same IRC socket')
        finally:
            w.close()
            await h.close()

asyncio.run(main())
