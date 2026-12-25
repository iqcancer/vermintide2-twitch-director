"""Run with the server venv and test-only lupa (includes the Lua 5.1 runtime)."""
import asyncio
import json
import sys
import tempfile
import unittest
from pathlib import Path

import aiohttp
from lupa.lua51 import LuaRuntime, lua_type
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
MOD = ROOT/'mod'/'mutitwitch'
sys.path.insert(0,str(ROOT/'server'))
from host import Host, BODY


def plain(x):
    if lua_type(x)!='table':
        return x
    keys=set(x.keys())
    if keys and keys==set(range(1,len(keys)+1)):
        return [plain(x[i]) for i in range(1,len(keys)+1)]
    return {k:plain(v) for k,v in x.items()}


def game(before=''):
    lua=LuaRuntime(register_eval=False,register_builtins=False)
    assert lua.eval('_VERSION')=='Lua 5.1'
    g=lua.globals()
    g.encode=lambda obj:json.dumps(plain(obj),ensure_ascii=False,allow_nan=False)
    g.decode=lambda s:lua.table_from(json.loads(s),recursive=True)
    g.source=lambda path:(MOD/(path+'.lua')).read_text('utf8')
    lua.execute(Path(__file__).with_name('mutitwitch_fixture.lua').read_text('utf8'))
    lua.execute(before)
    g.run((MOD/'mutitwitch.mod').read_text('utf8'))
    return lua


class LuaTests(unittest.TestCase):
    def test_package(self):
        lua=game()
        files=[*MOD.rglob('*.lua'),MOD/'mutitwitch.mod']
        self.assertEqual(len(files),7)
        for p in files:
            lua.compile(p.read_text('utf8'),name=p.name,mode='t')
        for lang,name in [('en','MutiTwitch Director'),('zh','MutiTwitch 导演桥')]:
            lua.globals().language=lang
            self.assertEqual(lua.eval('mod:localize("mod_name")'),name)
        lua.execute('for _,v in pairs(mod.loc) do assert(v.en and v.zh) end')
        self.assertNotIn('published_id',(MOD/'itemV2.cfg').read_text())
        with Image.open(MOD/'item_preview.png') as im:
            self.assertEqual(im.size,(256,256))
            self.assertEqual(im.format,'PNG')
        package=(MOD/'resource_packages/mutitwitch/mutitwitch.package').read_text()
        self.assertIn('scripts/mods/mutitwitch/*',package)
        self.assertIn('root_packages = false',(MOD/'bundle_stripping.sjson').read_text())

    def test_official_disabled_nonhost_conflict(self):
        game('MODDED_REALM=false').execute('assert(not B and mod.hooks==0 and not next(cmd) and t:connect()=="native")')
        game('old={is_enabled=function()return true end}').execute('''
            mod.on_all_mods_loaded()
            assert(#mod.messages==1 and mod.messages[1]:find("twitch_modded_unlock") and mod.hooks==0)
        ''')
        game().execute('''
            mod.enabled=false;mod.update(5)
            cmd.director_ping()
            assert(UIManager:is_ui_layout_hidden("twitch") and t:connect()=="native")
            assert(t:_handle_results(vote(1,"twitch_health_degen"))=="native")
            mod.enabled=true;net.is_server=false;mod.update(20)
            assert(t:_handle_results(t._current_vote)=="native" and t:connect()=="native")
            assert(#posts==0 and #requests==0 and #applied==0 and #rpcs==0)
        ''')

    def test_late_menus_and_weave(self):
        game().execute('''
            assert(not UIManager:is_ui_layout_disabled("deus_twitch") and not UIManager:is_ui_layout_hidden("TWITCH"))
            assert(UIManager:is_ui_layout_disabled("custom"))
            lazy();mod.update(.5)
            assert(not StartGameStateSettingsOverview:can_use_streaming())
            mod.update(.51)
            assert(StartGameStateSettingsOverview:can_use_streaming() and B.complete)
            assert(panel:_update_title_buttons_disable_status()==902)
            local buttons=panel._title_button_widgets
            assert(not buttons[1].is_layout_disabled and not buttons[1].content.button_hotspot.disable_button)
            assert(not buttons[2].content.button_hotspot.disable_button and buttons[3].content.button_hotspot.disable_button)
            assert(not panel:_streaming_disable_function())
            -- Chaos Wastes panel & PC Classic StartGameWindowGameMode must also unlock TWITCH tab.
            assert(deus_panel:_update_title_buttons_disable_status()==903)
            assert(not deus_panel._title_button_widgets[1].content.button_hotspot.disable_button)
            assert(deus_panel._title_button_widgets[2].content.button_hotspot.disable_button)
            assert(not deus_panel:_streaming_disable_function())
            game_mode_window:create_ui_elements()
            assert(not game_mode_window._game_mode_widgets[1].content.disabled)
            assert(not game_mode_window._game_mode_widgets[1].content.button_hotspot.disable_button)
            weave=true;panel:_update_title_buttons_disable_status()
            assert(panel:_streaming_disable_function() and buttons[1].content.button_hotspot.disable_button)
            local n=mod.hooks;mod.on_all_mods_loaded();mod.on_game_state_changed();mod.update(2)
            assert(n==mod.hooks)
        ''')

    def test_keep_auto_and_commands(self):
        game().execute('''
            cmd.director_host("127.0.0.2")
            for _,k in ipairs({"special_castle","inn_level","inn_level_skulls","inn_level_halloween",
                "inn_level_celebrate","inn_level_sonnstill","celebration","morris_hub"}) do
                level=k;local _,keep=B.level();assert(keep)
            end
            mod.update(0);mod.update(2.9);assert(#requests==0)
            mod.update(.1);assert(#requests==1)
            respond(requests[1],"",500)
            mod.update(9.99);assert(#requests==1)
            mod.update(.02);respond(requests[2],"",500)
            mod.update(10);respond(requests[3],"",500)
            mod.update(30);assert(#requests==3)
            level="bridge";mod.update(1);level="inn_level";mod.update(1)
            cmd.twitch_disconnect();mod.update(12)
            assert(#requests==3)
            cmd.twitch_connect("my_rat");assert(requests[4].url:find("login=my_rat",1,true))
            cmd.twitch_disconnect();cmd.twitch_status();cmd.director_status()
            assert(BackendManagerPlayFab:get_twitch_app_access_token()=="local_director_token")
            backend_token="real";assert(BackendManagerPlayFab:get_twitch_app_access_token()=="real")
            assert(PlayFabMirrorBase:get_twitch_app_access_token()=="local_director_token")
            B.manual_stop=false;t._num_retries=5;t:cb_request_twitch_access_token(false)
            assert(#requests==5 and t._num_retries==6)
            t:cb_request_twitch_access_token("ok");assert(#requests==5)
            -- Offline 6.14.2 has nil live_events interface; 401/network retry must never crash TwitchManager:update.
            t._num_retries=0;t._connecting=false;live_events=nil;main_time=10
            cmd.twitch_connect("my_rat")
            respond(requests[6],'{"status":401}',401)
            assert(t._should_retry and t._next_retry_time==15)
            t:update(.1,15)
            assert(not t._should_retry and #requests==7 and t._num_retries==1)
            -- Hosts mode auto-connect must wait for confirmed director ping, never hit real Twitch on startup.
            cmd.director_host("clear");t._connecting=false;t._connected=false;B.hosts_until=nil;B.attempts=0;B.next_auto=B.now
            local before=#requests;B.auto_connect();assert(#requests==before)
            B.hosts_until=B.now+60;B.auto_connect();assert(#requests==before+1)
            cmd.director_host("127.0.0.2")
            cmd.director_host("8.8.8.8");cmd.director_host("10.1.2.3","0")
            assert(mod.settings.director_host=="127.0.0.2")
            assert(B.private("127.23.45.67") and B.private("172.31.1.5") and B.private("192.168.0.2"))
            assert(not B.private("10.300.0.1") and not B.private("172.32.1.1") and not B.private("010.0.0.1"))
            cmd.director_host("192.168.2.1","8080","9999")
            assert(B.route()=="http://192.168.2.1:8080")
            cmd.director_host("clear");assert(B.route()=="https://api.twitch.tv")
        ''')

    def test_late_streams_and_hosts_guard(self):
        game('level="inn_level"').execute('''
            mod.update(0)
            assert(#posts==0 and requests[1].url=="https://api.twitch.tv/api/v2/mod/ping")
            respond(requests[1],'<html>not a director</html>',404)
            cmd.twitch_connect()
            respond(requests[2],'{"data":[{"id":"420","login":"test"}]}')
            cmd.twitch_disconnect()
            respond(requests[3],'{"data":[{"user_login":"rat"}]}')
            assert(not t._connected and not Managers.irc.settings)
            mod.update(9);assert(#posts==0)
            respond(requests[4],'{"ok":true,"boot_id":"local","multi_target_threshold":9,"mod_broadcast":false}')
            mod.update(.1);assert(#posts==1 and B.threshold()==9 and not B.server_broadcast)
            cmd.director_host("127.0.0.1")
            mod.update(12);assert(#requests==4)
        ''')

    def test_telemetry_throttle_timeout_stale_and_omissions(self):
        lua=game('level="inn_level"')
        lua.execute('''
            cmd.director_host("127.0.0.1")
            mod.update(0);respond(posts[1],'{"ok":true}')
            mod.update(2.99);assert(#posts==1);mod.update(.02);assert(#posts==2)
            level="bridge";mod.update(1);assert(#posts==2)
            mod.update(7.1);assert(#posts==3)
            respond(posts[2],'{"ok":true,"config":{"mod_broadcast":false}}')
            assert(B.flight and B.server_broadcast)
            respond(posts[3],'{"ok":true}')
            mod.update(.9);assert(#posts==3);mod.update(.11);assert(#posts==4)
            vote(41,"twitch_health_degen");respond(posts[4],'{"ok":true}')
            mod.update(.2);assert(#posts==4);mod.update(.11);assert(#posts==5)
            mod.update(7.99);assert(#posts==5);mod.update(.02);assert(#posts==6)
            respond(posts[5],'{"ok":true,"decision":{"vote_key":41,"choice":"#B"}}')
            assert(B.flight and not B.last_decision)
            respond(posts[6],'broken');assert(not B.flight)
            players={};t._current_vote=nil;mod.update(1)
        ''')
        self.assertTrue(json.loads(lua.eval('posts[1].body'))['in_keep'])
        data=json.loads(lua.eval('posts[7].body'))
        self.assertNotIn('players',data)
        self.assertNotIn('vote',data)
        self.assertNotIn('active_mutators',data['combat'])
        self.assertEqual(data['combat']['alive_bosses'],0)
        self.assertNotIn('buffs',json.loads(lua.eval('posts[3].body'))['players'][0])

    def test_husks_buffs_books_and_loading(self):
        lua=game()
        lua.execute('''
            cmd.director_host("127.0.0.1")
            local u=players[1].player_unit
            u.inventory_system._additional_items={slot_healthkit={items={{name="wpn_side_objective_tome_01"}}}}
            u.inventory_system.slots.slot_potion={item_template={name="wpn_grimoire_01"}}
            u.buff_system.active_buffs=function()
                local all={{template={name="twitch_health_regen"}},{name="twitch_health_regen"},{name="idle"}}
                for i=1,30 do all[#all+1]={name="potion_"..i} end
                return all
            end
            players[2].player_unit.status_system.is_pounced_down=function()return true end
            players[2].player_unit.inventory_system.get_slot_data=nil
            players[2].player_unit.inventory_system.slots.slot_grenade={item_data={name="bomb"}}
            ALIVE[players[3].player_unit]=nil;players[3].player_unit=nil
            players[4].unique_id=nil
            players[4].player_unit.inventory_system.slots.slot_ranged=nil
            players[5].career_name=function()error("loading")end
            bosses={{breed={name="rat_ogre"}}};ALIVE[bosses[1]]=Vector3(8,2,1)
            mutations={leash={active=true},unused={active=false}}
            mod.update(.1)
            -- Exiting StateIngame (3-2-1 countdown -> StateLoading) must halt all polling/unit reads immediately.
            mod.on_game_state_changed("exit","StateIngame")
            assert(not B.in_game)
            mod.update(5);assert(#posts==1)
            mod.on_game_state_changed("enter","StateIngame")
            mod.update(1.5);assert(#posts==1)
            mod.update(1.0);assert(#posts==2 and type(B.flight.body)=="string")
        ''')
        data=json.loads(lua.eval('posts[1].body'))
        ps=data['players']
        self.assertEqual([p['profile_index'] for p in ps],[1,1,1,2,2,3,3,3])
        self.assertEqual((ps[0]['ammo_ratio'],ps[1]['ammo_ratio']),(.25,.6))
        self.assertNotIn('ammo_ratio',ps[3])
        self.assertEqual(ps[3]['player_id'],'peer4:1')
        self.assertTrue(ps[1]['disabled'] and ps[2]['dead'])
        self.assertEqual(ps[1]['slots']['grenade'],'bomb')
        self.assertEqual((data['map']['tomes'],data['map']['grimoires']),(1,1))
        self.assertEqual(data['combat']['active_mutators'],['leash'])
        self.assertEqual(data['combat']['alive_bosses'],['rat_ogre'])
        self.assertEqual(len(set(ps[0]['buffs'])),24)
        self.assertEqual(ps[0]['buffs'][0],'twitch_health_regen')

    def test_deus_map_without_units_and_peer_fallback(self):
        lua=game()
        lua.execute('''
            cmd.director_host("127.0.0.1")
            make_team(3);level="dlc_morris_map";mode="unknown"
            for _,p in ipairs(players) do ALIVE[p.player_unit]=nil;p.player_unit=nil end
            local calls=0
            local function unsafe()calls=calls+1 end
            ScriptUnit.has_extension=unsafe;Unit.alive=unsafe
            conflict.main_path_completion=unsafe;conflict.alive_bosses=unsafe
            controller={
                get_current_node=function()return {theme="khorne",run_progress=.61} end,
                get_player_health_percentage=function(_,peer,lid)
                    if lid==1 then return ({peer1=.4,peer2=1,peer3=0})[peer] end
                end,
                get_player_health_state=function(_,peer)
                    return ({peer1="wounded",peer2="healthy",peer3="dead"})[peer]
                end,
                get_player_consumable_healthkit_slot=function()return "first_aid_kit" end,
                get_player_consumable_potion_slot=function()return "speed_boost_potion" end,
                get_player_consumable_grenade_slot=function()return "frag_grenade_t1" end,
                get_player_ranged_ammo=function()return .65 end,
                get_player_soft_currency=function(_,peer)return peer=="peer1" and 0 or 220 end,
                get_peers=function()return {"peer2","peer1","peer2"} end,
                get_player_profile=function(_,peer,lid)if peer=="peer2" then return 2,1 end end,
                get_player_name=function(_,peer)return "name-"..peer end,
            }
            mod.update(.1);respond(posts[1],'{"ok":true}')
            players={};level="other";mode="map_deus"
            mod.update(1);assert(calls==0)
            respond(posts[2],'{"ok":true}')
            make_team(1);level="arena";mode="deus";ScriptUnit.has_extension=nil
            mod.update(1)
        ''')
        first,second,combat=[json.loads(lua.eval(f'posts[{i}].body')) for i in (1,2,3)]
        self.assertTrue(first['map']['is_deus'])
        self.assertEqual(first['map']['progress'],.61)
        p,q,r=first['players']
        self.assertTrue(p['wounded'] and p['alive'] and not p['dead'])
        self.assertTrue(q['alive'] and not q['wounded'] and not q['dead'])
        self.assertTrue(r['dead'] and not r['alive'])
        self.assertEqual((p['health_state'],p['perm_hp_ratio'],p['ammo_ratio']),('wounded',.4,.65))
        self.assertEqual(p['slots'],dict(healthkit='first_aid_kit',potion='speed_boost_potion',grenade='frag_grenade_t1'))
        self.assertEqual((p['coins'],q['coins']),(0,220))
        self.assertEqual([p['player_id'] for p in second['players']],['peer1:1','peer2:1'])
        self.assertEqual(second['players'][1]['name'],'name-peer2')
        self.assertEqual(second['players'][1]['profile_index'],2)
        self.assertEqual(second['players'][0]['perm_hp_ratio'],.4)
        self.assertEqual(combat['players'][0]['coins'],0)

    def test_deus_duplicate_level_keys_and_next_shrine(self):
        lua=game()
        lua.execute('''
            cmd.director_host("127.0.0.1")
            mode="map_deus";level="dlc_morris_map"
            local graph={
                left={node_key="left",base_level="forest",node_type="ingame",level_type="TRAVEL",
                    theme="tzeentch",curse="curse_egg_of_tzeentch",minor_modifier_group={"increased_healing"},
                    terror_event_power_up="health",terror_event_power_up_rarity="rare",grant_random_power_up_count=2,
                    conflict_settings="deus_skaven_beastmen",run_progress=.7,next={"end_stage","shop"}},
                right={base_level="forest",level_type="SIGNATURE",minor_modifier_group={},next={"end_stage"}},
                shop={base_level="shop_harmony",node_type="shop",level_type="SHOP"},
                end_stage={base_level="end",level_type="ARENA"}
            }
            controller={get_graph_data=function()return graph end,
                get_current_node=function()return {next={"left","right"}}end}
            local id="twitch_vote_deus_select_level_forest"
            TwitchVoteTemplates[id]={cost=0,text="森林",level_name="forest"}
            t._current_vote={activated=true,vote_key=23,vote_type="standard_vote",vote_templates={id,id}}
            mod.update(1)
        ''')
        left,right=[o['deus_node'] for o in json.loads(lua.eval('posts[1].body'))['vote']['options']]
        self.assertEqual(left,dict(node_key='left',name='forest',base_level='forest',node_type='ingame',
            level_type='TRAVEL',theme='tzeentch',curse='curse_egg_of_tzeentch',minor_modifier_group=['increased_healing'],
            terror_event_power_up='health',terror_event_power_up_rarity='rare',grant_random_power_up_count=2,
            conflict_settings='deus_skaven_beastmen',run_progress=.7,leads_to_shop=True))
        self.assertEqual(right['node_key'],'right')
        self.assertFalse(right['leads_to_shop'])
        self.assertNotIn('minor_modifier_group',right)

    def test_five_unique_heroes_mask_glow_and_isolation(self):
        game().execute('''
            set_heroes({1,1,3,4,5,2,3,4})
            local ui=new_ui(1)
            ui:_show_multiple_choice_vote()
            local w=ui._widgets
            for i=1,5 do
                local c=w["hero_"..i].content
                assert(c.profile_index==i and c.portrait:find("hero"..i.."_"))
                assert(w["hero_vote_"..i].content.text=="#"..string.char(64+i))
            end
            assert(w.hero_1.content.portrait=="hero1_job1_twitch")
            assert(w.hero_5.content.masked_portrait=="hero5_job1_masked")
            for _,pair in ipairs({{"hero_1","hero_5"},{"hero_vote_1","hero_vote_5"},
                                  {"hero_glow_1","hero_glow_5"},{"vote_input_rect_a","vote_input_rect_e"}}) do
                local a,b=w[pair[1]],w[pair[2]]
                assert(a.offset[1]==0 and b.offset[1]==-96)
                assert(a.content~=b.content and a.offset~=b.offset and a.style~=b.style)
                assert(ui.initial[pair[1]].offset[1]==0 and not ui.initial[pair[2]])
            end
            ui._active_vote.vote_percentages={.2,0,0,0,.8}
            ui:_update_multiple_votes_ui(.1)
            assert(w.hero_glow_5.content.visible and not w.hero_glow_1.content.visible)
            assert(w.timer.content.text==5 and ui.sfx==5)
            local m=w.hero_5.style.mask
            assert(math.abs(m.texture_size[2]-86.4*.8)<.001 and m.base_size[2]==86.4)
            ui._active_vote.vote_percentages={0,0,0,0,1}
            ui:_update_multiple_votes_ui(.1)
            assert(m.texture_size[2]==86.4 and w.hero_1.style.mask.texture_size[2]==0)
            assert(ui.initial.hero_1.style.mask.texture_size[2]==86.4)
            assert(ui.initial.hero_1.content.portrait=="unit_frame_portrait_default")
            local another=new_ui(2);another:_show_multiple_choice_vote()
            assert(another._widgets.hero_5.offset[1]==-96 and another._widgets.hero_5.style.mask~=m)
        ''')

    def test_duplicate_profiles_and_small_teams(self):
        game().execute('''
            set_heroes({1,1,3,4,4,5})
            ALIVE[players[1].player_unit]=nil
            local ui=new_ui(2);ui:_show_multiple_choice_vote()
            local w=ui._widgets
            assert(w.hero_1.content.portrait=="hero1_job2_twitch")
            for i,p in ipairs({1,3,4,5}) do
                assert(w["hero_"..i].content.profile_index==p)
                assert(w["hero_vote_"..i].content.text==ui._active_vote.inputs[p])
            end
            assert(not w.hero_5 and not w.vote_input_rect_e)
            for _,profiles in ipairs({{5},{3,5},{1,3,5},{1,1,3,5}}) do
                set_heroes(profiles)
                ui:_show_multiple_choice_vote()
                local n=math.min(3,#profiles)
                local widgets=ui._widgets
                for i=n+1,5 do
                    assert(not widgets["hero_"..i] and not widgets["hero_glow_"..i])
                    assert(not widgets["hero_vote_"..i] and not widgets["vote_input_rect_"..string.char(96+i)])
                end
                ui._active_vote.vote_percentages={[5]=1}
                ui:_update_multiple_votes_ui(.1)
                assert(widgets["hero_vote_"..n].content.text=="#E" and widgets["hero_glow_"..n].content.visible)
            end
            mod.enabled=false;mod.on_disabled()
            assert(ui:_update_multiple_votes_ui(.1)=="native")
            ui:_show_multiple_choice_vote()
            assert(ui._widgets.hero_4 and not ui._widgets.hero_5)
        ''')

    def test_first_applied_index_after_replacement_or_failure(self):
        game().execute('''
            set_heroes({1,1,3,4,4,5})
            players[1].player_unit.status_system.downed=true
            ALIVE[players[2].player_unit]=nil
            B.decisions_by_vote_key["31"]={target_player_ids={"id1"}}
            t:_handle_results(vote(31,"twitch_health_degen"))
            local first=B.result_targets["31"][1]
            local idx=first.data.profile_index
            assert(idx~=1 and first.player==players[applied[1][1]])
            assert(events[1][3]==idx and rpcs[1][5]==idx and rpcs[1][6]==44)
            set_heroes({1,1,2,2,3,4,5})
            local system=Managers.state.entity:system("buff_system")
            local prev=system.add_buff
            function system:add_buff(unit,...)
                if unit.index==3 then return false end
                return prev(self,unit,...)
            end
            B.decisions_by_vote_key["32"]={target_player_ids={"id3","id7"}}
            t:_handle_results(vote(32,"twitch_health_degen"))
            assert(#B.result_targets["32"]==1 and B.result_targets["32"][1].player==players[7])
            assert(events[2][3]==5 and rpcs[2][5]==5 and rpcs[2][6]==44)
            local ui=new_ui(32);ui:_show_multiple_choice_result()
            assert(ui._widgets.winner_text.content.text=="玩家7" and not ui._widgets.winner_portrait_2)
            system.add_buff=function()return false end
            B.decisions_by_vote_key["33"]={target_player_ids={"id3","id7"}}
            t:_handle_results(vote(33,"twitch_health_degen"))
            assert(#B.result_targets["33"]==2 and events[3][3]==2 and rpcs[3][5]==2)
        ''')

    def test_exact_career_and_double_result(self):
        game().execute('''
            set_heroes({1,1,3,3})
            B.decisions_by_vote_key["41"]={target_player_ids={"id4"}}
            t:_handle_results(vote(41,"twitch_health_degen"))
            assert(events[1][3]==3 and rpcs[1][5]==3 and rpcs[1][6]==44)
            local ui=new_ui(41)
            players[4].career_index=function()error("gone")end
            ui:_show_multiple_choice_result()
            local w=ui._widgets
            assert(w.winner_text.content.text=="玩家4" and w.winner_portrait.content.portrait=="hero3_job4")
            assert(w.winner_portrait.content.visible and not w.winner_portrait_2)
            assert(ui._result_timer==3 and ui.ended==1 and w.result_text.content.text=="测试标题")
            set_heroes({1,1,2,3,4,5,5,5})
            B.decisions_by_vote_key["42"]={target_player_ids={"id7","id8"}}
            t:_handle_results(vote(42,"twitch_health_degen"))
            assert(events[2][3]==5 and rpcs[2][5]==5)
            ui=new_ui(42);ui:_show_multiple_choice_result()
            w=ui._widgets
            local a,b=w.winner_portrait,w.winner_portrait_2
            assert(a.content.portrait=="hero5_job3" and b.content.portrait=="hero5_job4")
            assert(a.content.visible and b.content.visible and a.offset[1]==-b.offset[1])
            assert(b.offset[1]-a.offset[1]>=96 and a.offset[2]==b.offset[2])
            assert(w.winner_text.content.text=="玩家7、玩家8" and w.result_icon.content.texture_id=="icon")
            SPProfiles[5].careers[4]=nil
            ui:_show_multiple_choice_result()
            assert(not ui._widgets.winner_portrait_2 and ui._widgets.winner_text.content.text=="玩家7、玩家8")
            mod.on_game_state_changed("enter","StateLoading")
            assert(not next(B.result_targets))
            ui:_show_multiple_choice_result()
            assert(ui._widgets.winner_text.content.text=="native")
        ''')

    def test_alive_position_lookup_and_destroyed_units(self):
        game().execute('''
            cmd.director_host("127.0.0.1")
            make_team(4)
            local unit=players[1].player_unit
            assert(ALIVE==POSITION_LOOKUP and ALIVE[unit]=="pos1")
            unit.inventory_system.slots.slot_potion={item_data={name="brew"}}
            bosses={{breed={name="rat_ogre"}}}
            ALIVE[bosses[1]]=Vector3(1,2,3)
            mod.update(.1)
            local report=cjson.decode(posts[1].body)
            local p=report.players[1]
            assert(B.roster()[1].data.alive and p.alive and not p.dead)
            assert(math.abs(p.perm_hp_ratio-.92)<.001 and p.slots.potion=="brew")
            assert(report.combat.alive_bosses[1]=="rat_ogre")
            respond(posts[1],'{"ok":true}')
            B.decisions_by_vote_key["51"]={target_player_ids={"id1"}}
            t:_handle_results(vote(51,"twitch_health_degen"))
            assert(applied[1][1]==1)
            ALIVE[unit]=nil
            ALIVE[bosses[1]]=nil
            assert(not B.roster()[1].data.alive)
            t._current_vote=nil
            mod.update(1.1)
            report=cjson.decode(posts[2].body)
            assert(report.players[1].dead and report.players[1].perm_hp_ratio==0)
            assert(report.combat.alive_bosses==0)
            B.decisions_by_vote_key["52"]={target_player_ids={"id1"}}
            t:_handle_results(vote(52,"twitch_health_degen"))
            assert(applied[2][1]~=1)
            ALIVE[unit]=false
            assert(not B.unit_alive(unit))
            ALIVE=nil;POSITION_LOOKUP=nil
            assert(not B.unit_alive(unit) and alive_calls==0)
        ''')

    def test_seven_gifts_host_bot_remote_and_inventory(self):
        game().execute('''
            local key=0
            for i,pickup in ipairs(gift_names) do
                local settings=AllPickups[pickup]
                local slot,item=settings.slot_name,settings.item_name
                local sid=NetworkLookup.equipment_slots[slot]
                for _,target in ipairs({1,4,2}) do
                    for _,mode in ipairs({"empty","extra","full","book"}) do
                        make_team(4)
                        key=key+1
                        local p=players[target]
                        local inv=p.player_unit.inventory_system
                        inv.wielded=slot
                        if i%2==0 then inv._world="inventory" end
                        local old
                        if mode~="empty" then
                            local book=slot=="slot_healthkit" and "wpn_side_objective_tome_01"
                                or slot=="slot_potion" and "wpn_grimoire_01"
                            old={item_data={name=mode=="book" and book or "existing"}}
                            inv.slots[slot]=old
                            inv.storable=mode=="extra"
                        end
                        local e,r,s,d=#events,#rpcs,#sounds,#dropped
                        B.decisions_by_vote_key[tostring(key)]={target_player_ids={"id"..target}}
                        t:_handle_results(vote(key,"twitch_give_"..pickup))
                        assert(chats[key]:find(p:name(),1,true) and rpcs[#rpcs][6]==44)
                        local rpc=rpcs[r+1]
                        if old then assert(inv.slots[slot]==old and not inv.switched) end
                        if p.remote then
                            assert(#rpcs==r+2 and rpc[1]=="rpc_give_equipment" and rpc[2]=="peer2")
                            assert(rpc[3]==101 and rpc[4]==102 and rpc[5]==sid and rpc[6]==i+1)
                            assert(rpc[7][1]==2 and rpc[7][3]==1.5)
                            assert(inv.slots[slot]==old and not inv.stored and #dropped==d)
                        elseif mode=="empty" then
                            assert(inv.slots[slot]==ItemMasterList[item] and #dropped==d)
                            assert(inv.switched[1]==slot and inv.switched[2]=="picked_up_object")
                            assert(#rpcs==r+2 and rpc[1]=="rpc_add_equipment" and rpc[2]==100+target)
                            assert(rpc[3]==sid and rpc[4]==i+1 and rpc[5]==15)
                        elseif mode=="extra" then
                            assert(inv.stored==ItemMasterList[item] and #dropped==d and #rpcs==r+1)
                        else
                            assert(not inv.stored and #dropped==d+1 and #rpcs==r+1)
                            local drop=dropped[d+1]
                            assert(drop[1]==32+i and drop[2][1]==target and drop[2][3]==1.5)
                            assert(drop[3]=="identity" and drop[4]==7)
                        end
                        if target==1 and (mode=="empty" or mode=="extra") then
                            local feedback=events[e+1]
                            assert(#events==e+2 and feedback[1]=="give_item_feedback")
                            assert(feedback[2]=="mutitwitch_"..key.."_"..item)
                            assert(feedback[3]==p and feedback[4]==item and #sounds==s+1)
                            assert(sounds[s+1][1]=="audio:"..(inv._world or "level_world"))
                            assert(sounds[s+1][2]==settings.pickup_sound_event)
                        else
                            assert(#events==e+1 and #sounds==s)
                        end
                        assert(events[#events][1]=="finish_vote_ui")
                    end
                end
            end
            assert(key==84 and #warnings==0 and alive_calls==0)
        ''')

    def test_giver_and_drop_fallbacks_and_error_isolation(self):
        game().execute('''
            make_team(4)
            local function gift(key,id)
                B.decisions_by_vote_key[tostring(key)]={target_player_ids={"id"..id}}
                t:_handle_results(vote(key,"twitch_give_first_aid_kit"))
                return rpcs[#rpcs-1]
            end
            ALIVE[players[1].player_unit]=nil
            assert(gift(1,2)[3]==103)
            ALIVE[players[3].player_unit]=nil
            ALIVE[players[4].player_unit]=nil
            assert(gift(2,2)[3]==102)
            make_team(4)
            local u=players[1].player_unit
            local inv=u.inventory_system
            WwiseWorld.trigger_event=function() error("audio unavailable") end
            gift(3,1)
            assert(events[#events-1][1]=="give_item_feedback" and inv.slots.slot_healthkit)
            POSITION_LOOKUP[u]=Vector3(10,20,99)
            Quaternion=nil
            gift(4,1)
            assert(dropped[1][2]==POSITION_LOOKUP[u] and dropped[1][3]=="rotation")
            net.network_transmit.send_rpc=function()error("failed delivery")end
            gift(5,2)
            assert(#warnings==1 and warnings[1]:find("failed delivery",1,true))
            assert(rpcs[#rpcs][6]==44 and #chats==5 and alive_calls==0)
        ''')

    def test_all_twelve_templates_and_inventory_failure(self):
        game().execute('''
            make_team(4)
            local buffs={
                twitch_health_degen="twitch_health_degen",
                twitch_vote_activate_root="twitch_vote_buff_root",
                twitch_vote_hemmoraghe="twitch_vote_buff_hemmoraghe",
                twitch_vote_infinite_bombs="twitch_vote_buff_infinite_bombs",
                twitch_vote_invincibility="twitch_vote_buff_invincibility"
            }
            local key=0
            local function finish(template,target)
                key=key+1
                B.decisions_by_vote_key[tostring(key)]={target_player_ids={target,"id1"}}
                local v=vote(key,template)
                t:_handle_results(v)
                assert(v.winning_template_name==template and rpcs[#rpcs][6]==44)
                assert(#chats==key and #events==key)
            end
            for template,expected in pairs(buffs) do
                finish(template,"id3")
                assert(#applied==key and applied[key][1]==3 and applied[key][2]==expected)
            end
            for i,name in ipairs({"first_aid_kit","healing_draught","damage_boost_potion","speed_boost_potion",
                                  "cooldown_reduction_potion","frag_grenade_t1","fire_grenade_t1"}) do
                local slot=i<=2 and "slot_healthkit" or i<=5 and "slot_potion" or "slot_grenade"
                NetworkLookup.equipment_slots[slot]=i
                NetworkLookup.item_names[name]=20+i
                AllPickups[name]={slot_name=slot,item_name=name}
                finish("twitch_give_"..name,"id2")
                local rpc=rpcs[#rpcs-1]
                assert(rpc[1]=="rpc_give_equipment" and rpc[2]=="peer2" and rpc[5]==i and rpc[6]==20+i)
            end
            assert(key==12 and not native)
            local inv=players[1].player_unit.inventory_system
            inv.get_slot_data=function()error("not ready")end
            inv.equipment=nil
            ItemMasterList.first_aid_kit={name="kit"}
            finish("twitch_give_first_aid_kit","id1")
            assert(#dropped==1 and not inv.slots.slot_healthkit)
        ''')

    def test_selection_fallback_and_local_delivery(self):
        game().execute('''
            local v=vote(1,"twitch_health_degen")
            make_team(4);assert(t:_handle_results(v)=="native")
            make_team(8);assert(t:_handle_results(vote(2,"unknown"))=="native")
            v=vote(3,"twitch_health_degen");v.vote_type="standard_vote";assert(t:_handle_results(v)=="native")
            for i,n in ipairs({6,7,8}) do
                make_team(n);applied={}
                v=vote(10+i,"twitch_vote_activate_root")
                players[1].player_unit.status_system.downed=true
                B.decisions_by_vote_key[tostring(10+i)]={target_player_ids={"gone","id1","id2","id2"}}
                t:_handle_results(v);t:_handle_results(v)
                assert(#applied==(n>=7 and 2 or 1) and applied[1][1]==2 and applied[1][2]=="twitch_vote_buff_root")
                if n>=7 then assert(applied[2][1]==3) end
            end
            mod:set("override_target_threshold",9)
            v=vote(21,"twitch_give_first_aid_kit")
            B.decisions_by_vote_key["21"]={target_player_ids={"id4","id3"}}
            local inv=players[4].player_unit.inventory_system
            t:_handle_results(v)
            assert(inv.slots.slot_healthkit.name=="kit" and rpcs[#rpcs-1][1]=="rpc_add_equipment")
            inv.storable=true
            B.decisions_by_vote_key["22"]={target_player_ids={"id4"}}
            t:_handle_results(vote(22,"twitch_give_first_aid_kit"))
            assert(inv.stored.name=="kit")
            local before=#chats;cmd.director_broadcast("off")
            t:_handle_results(vote(23,"twitch_vote_invincibility"));assert(#chats==before)
            cmd.director_broadcast("on");B.server_broadcast=false
            t:_handle_results(vote(24,"twitch_vote_infinite_bombs"));assert(#chats==before)
            B.server_broadcast=true;chat_rpcs={}
            cmd.director_say("公屏测试")
            assert(#chat_rpcs==2 and chat_rpcs[1].is_sys==true and chat_rpcs[1].lid==0 and chat_rpcs[1].loc==false and chat_rpcs[1].pop==true and chat_rpcs[1].mtype==9)
            assert(chat_rpcs[1].msg=="【导演】公屏测试" and chats[#chats]=="【导演】公屏测试")
            Managers.chat.add_local_system_message=function() error("no local") end
            local before_echo=#mod.messages
            t:_handle_results(vote(25,"twitch_vote_hemmoraghe"));assert(#mod.messages>before_echo)
        ''')



class BridgeTests(unittest.IsolatedAsyncioTestCase):
    """Only the transport is adapted. The Lua codec input, routes, callbacks,
    actual server decision and IRC traffic are all checked on both paths."""

    async def asyncSetUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.now=100
        h=self.host=Host(Path(tmp.name),'127.0.0.1',True)
        h.clock=lambda:self.now
        h.db.config({'personality':'merciful'})
        h.consume=asyncio.Event().wait  # no OCR work in this test
        await h.start()
        self.addAsyncCleanup(h.close)
        self.session=aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=5),trust_env=False)
        self.addAsyncCleanup(self.session.close)
        self.lua=game()
        self.g=self.lua.globals()

    async def exchange(self,req,path):
        self.assertEqual(req.url,self.base+path)
        headers=dict(s.split(': ',1) for s in plain(req.h))
        if req.body is not None:
            self.assertEqual(headers['Content-Type'],'application/json')
        # Never resolve api.twitch.tv, consult a proxy or trust a machine root.
        ssl=True
        if self.direct:
            url=req.url
        else:
            self.assertEqual(req.opts[54],2)
            url='https://127.0.0.1:%d%s'%(self.host.live['api_port'][1],path)
            ssl=aiohttp.Fingerprint(bytes.fromhex(self.host.pin))
        async with self.session.request('POST' if req.body else 'GET',url,headers=headers,
                                        ssl=ssl,data=req.body,allow_redirects=False) as res:
            body=await res.read()
            self.assertEqual(res.status,200,body)
            if path.startswith('/helix/'):
                self.assertEqual(body,BODY)
            self.g.respond(req,body.decode(),res.status)
            return json.loads(body)

    async def connect(self,direct):
        g,h=self.g,self.host
        self.direct=direct
        irc=h.live['irc_port'][1]
        if direct:
            port=h.live['mod_port'][1]
            g.cmd.director_host('127.0.0.1',str(port),str(irc))
            self.base=f'http://127.0.0.1:{port}'
        else:
            self.base='https://api.twitch.tv'
        g.cmd.twitch_connect('rat')
        await self.exchange(g.requests[1],'/helix/users?login=rat')
        await self.exchange(g.requests[2],'/helix/streams?user_id=420')
        self.assertEqual(plain(g.IRCManager.settings),dict(channel_name='#rat',
            address='127.0.0.1' if direct else 'irc.chat.twitch.tv',port=irc if direct else 6667))
        self.reader,self.writer=await asyncio.open_connection(*h.live['irc_port'])
        self.addAsyncCleanup(self.writer.wait_closed)
        self.addCleanup(self.writer.close)
        self.writer.write(b'JOIN #rat\r\nPING :ready\r\n')
        self.assertEqual(await self.line(),b'PONG :ready\r\n')
        g.cmd.director_ping()
        ping=await self.exchange(g.requests[3],'/api/v2/mod/ping')
        self.assertEqual(ping['irc_port'],irc)
        self.assertEqual(ping['boot_id'],h.boot)

    async def line(self):
        return await asyncio.wait_for(self.reader.readline(),2)

    async def report(self,source,count,repeat=False):
        self.now+=3
        g=self.g
        n=len(g.posts)
        self.lua.execute(source)
        self.assertEqual(len(g.posts),n+1)
        req=g.posts[n+1]
        data=json.loads(req.body)
        result=await self.exchange(req,'/api/v2/mod/state')
        d=result['decision']
        self.assertEqual(d['source'],'smart')
        self.assertEqual(d['target_count'],count)
        self.assertEqual(len(set(d['target_player_ids'])),count)
        # cjson decodes [] and {} to the same empty Lua table.
        self.assertEqual(plain(g.B.last_decision),plain(g.decode(json.dumps(d))))
        self.assertEqual(self.host.history[0]['data_source'],'mod')
        if not repeat:
            self.assertIn((' PRIVMSG #rat :'+d['choice']+'\r\n').encode(),await self.line())
        return data,d

    async def exercise(self,direct):
        await self.connect(direct)
        g,E=self.g,self.lua.execute
        data,d=await self.report('v=vote(1,"twitch_health_degen");t.locked_breed_packages.test_breed=true;mod.update(.1)',2)
        self.assertEqual([p['profile_index'] for p in data['players']],[1,1,1,2,2,3,3,3])
        self.assertTrue(all('buffs' not in p for p in data['players']))
        self.assertNotIn('active_mutators',data['combat'])
        self.assertEqual(data['combat']['alive_bosses'],0)
        self.assertEqual(data['vote']['options'],[{'tag':'#'+c} for c in 'ABC'])
        self.assertEqual(d['target_player_ids'],['id1','id2'])
        self.assertEqual(len(g.chats),0)
        E('t:_handle_results(v);t:_handle_results(v)')
        self.assertEqual(plain(g.applied),[[1,'twitch_health_degen'],[2,'twitch_health_degen']])
        self.assertEqual(plain(g.rpcs[1]),['rpc_update_twitch_vote',56,1,'',1,44])
        self.assertEqual(plain(g.events[1]),['finish_vote_ui',1,1])
        self.assertEqual(plain(g.unlocks),['test_breed'])
        self.assertEqual(g.v.winning_template_name,'twitch_health_degen')
        self.assertEqual(len(g.chats),1)
        self.assertIn(d['comment'],g.chats[1])

        self.host.db.config({'personality':'cruel'})
        data,d=await self.report('''
            book="wpn_side_objective_tome_01"
            localInv=players[1].player_unit.inventory_system
            localInv.slots.slot_healthkit={item_data={name=book}}
            players[2].player_unit.inventory_system.slots.slot_healthkit={item_data={name="kit"}}
            v=vote(2,"twitch_give_first_aid_kit");mod.update(.31)
        ''',2)
        self.assertEqual(data['map']['tomes'],1)
        self.assertEqual(d['target_player_ids'],['id1','id2'])
        E('t:_handle_results(v);assert(localInv.slots.slot_healthkit.item_data.name==book)')
        self.assertEqual(plain(g.dropped),[[33,[1,0,1.5],'identity',7]])
        self.assertEqual(plain(g.rpcs[2]),['rpc_give_equipment','peer2',101,102,4,2,[2,0,1.5]])
        self.assertEqual(plain(g.rpcs[3]),['rpc_update_twitch_vote',56,2,'',1,44])
        self.assertEqual(len(g.chats),2)
        for name in ['医疗用品','玩家1','玩家2']:
            self.assertIn(name,g.chats[2])

        self.host.db.config({'personality':'merciful'})
        for n,count in [(6,1),(7,2)]:
            before=len(g.applied)
            _,d=await self.report(f'make_team({n});v=vote({n},"twitch_health_degen");mod.update(.31)',count)
            if n==7:
                E('players[1].player_unit.status_system.downed=true')
            E('t:_handle_results(v)')
            self.assertEqual(len(g.applied)-before,count)
            if n==7:
                self.assertEqual({g.applied[i][1] for i in (before+1,before+2)},{2,3})
                self.assertIn('玩家3',g.chats[4])
                self.assertNotIn('玩家1',g.chats[4])

        data,d=await self.report('''
            make_team(8);level="map_deus";mode="map_deus"
            for _,player in pairs(players) do ALIVE[player.player_unit]=nil;player.player_unit=nil end
            controller={get_graph_data=function()return {
                shop={base_level="shop_harmony",level_type="SHOP",node_type="shop",minor_modifier_group={}},
                arena={base_level="trial",theme="khorne",curse="bloodlust",level_type="arena",
                    terror_event_power_up="strong",minor_modifier_group={"tough","rage"}}} end,
                get_player_soft_currency=function()return 150 end,
                get_player_health_percentage=function()return .86 end,
                get_current_node=function()return {next={"shop","arena"},run_progress=.5,theme="nurgle",curse="pox"} end}
            local a,b="twitch_vote_deus_select_level_trial","twitch_vote_deus_select_level_store"
            TwitchVoteTemplates[a]={cost=0,text="试炼",level_name="trial"}
            TwitchVoteTemplates[b]={cost=0,text="神龛",level_name="shop_harmony"}
            v={activated=true,vote_type="standard_vote",vote_templates={a,b},vote_key=1,timer=5}
            t._current_vote=v;mod.update(.31)
        ''',0)
        self.assertTrue(data['map']['is_deus'])
        self.assertEqual(data['map']['theme'],'nurgle')
        a,b=data['vote']['options']
        self.assertEqual(a['deus_node']['minor_modifier_group'],['tough','rage'])
        self.assertNotIn('minor_modifier_group',b['deus_node'])
        self.assertEqual(b['deus_node']['shop_type'],'shop_harmony')
        self.assertTrue(all(p['alive'] and p['perm_hp_ratio']==.86 for p in data['players']))
        self.assertIn('和谐神龛',d['broadcast_text'])
        self.assertIn('人均硬币 150',d['broadcast_text'])
        self.assertIn('压力 10%',d['reason'])
        self.assertEqual(d['choice'],'#B')
        self.assertEqual(g.chats[5],"【导演】"+d['broadcast_text'])
        _,cached=await self.report('mod.update(1.1)',0,True)
        self.assertEqual(cached,d)
        self.assertEqual(len(g.chats),5)
        self.assertEqual(E('return t:_handle_results(v)'),'native')
        self.writer.write(b'PING :once\r\n')
        self.assertEqual(await self.line(),b'PONG :once\r\n')

    async def test_direct_http(self):
        await self.exercise(True)

    async def test_hosts_https(self):
        await self.exercise(False)


if __name__=="__main__": unittest.main(verbosity=2)
