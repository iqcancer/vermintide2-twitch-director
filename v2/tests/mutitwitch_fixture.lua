-- Hermetic VMF/engine boundary. Requests are queued; Python alone talks to
-- ephemeral loopback sockets. Empty Lua tables encode to objects, as in game.
MODDED_REALM,IS_WINDOWS=true,true
local id="mutitwitch"
fassert=assert
mod={enabled=true,settings={},commands={},messages={},hooks=0}
function get_mod(name)
    if name==id then return mod elseif name=="twitch_modded_unlock" then return old end
end
function mod:is_enabled() return self.enabled end
function mod:get(k) return self.settings[k] end
function mod:set(k,v) self.settings[k]=v end
function mod:dofile(file) return assert(loadstring(source(file),file))() end
function mod:echo(fmt,...) table.insert(self.messages,string.format(fmt,...)) end
warnings={}
function mod:warning(fmt,...) warnings[#warnings+1]=string.format(fmt,...) end
function mod:localize(k,...) return string.format(assert(self.loc[k])[language or "zh"],...) end
function mod:command(k,desc,f) assert(desc and not self.commands[k]);self.commands[k]=f end
function mod:hook(obj,k,f)
    local orig=assert(obj[k])
    self:hook_origin(obj,k,function(...) return f(orig,...) end)
end
function mod:hook_origin(obj,k,f)
    self.hooks=self.hooks+1
    obj[k]=f
end
function new_mod(name,files)
    assert(name==id)
    mod.loc=mod:dofile(files.mod_localization)
    mod.data=mod:dofile(files.mod_data)
    for _,w in ipairs(mod.data.options.widgets) do
        assert(mod.loc[w.setting_id])
        mod.settings[w.setting_id]=w.default_value
    end
    mod:dofile(files.mod_script)
    B=mod.bridge; cmd=mod.commands
end
function run(src)
    local entry=assert(loadstring(src))()
    assert(entry.packages[1]=="resource_packages/mutitwitch/mutitwitch")
    entry.run()
end
cjson={encode=function(t)return encode(t) end,decode=function(s)return decode(s) end}
function Localize(key) return key=="vote_med" and "医疗用品" or key end
local function const(v) return function()return v end end
UIManager={is_ui_layout_disabled=const(true),is_ui_layout_hidden=const(true)}
function lazy()
    StartGameStateSettingsOverview={can_use_streaming=const(false),on_enter=function()return "entered" end}
    panel={_is_in_quickplay_weave_menu=function()return weave end,_streaming_disable_function=const(true),
        on_enter=function(self) self:_update_title_buttons_disable_status() end,
        _title_button_widgets={{content={layout_name="twitch",button_hotspot={}}},
            {disable_function_name="_streaming_disable_function",content={button_hotspot={}}},
            {content={layout_name="adventure",button_hotspot={}}}}}
    function panel:_update_title_buttons_disable_status()
        for _,w in ipairs(self._title_button_widgets) do
            w.content.button_hotspot.disable_button=true
            w.is_layout_disabled=true
        end
        return 902
    end
    StartGameWindowPanelConsole=panel
    deus_panel={_is_in_quickplay_weave_menu=function()return weave end,_streaming_disable_function=const(true),
        on_enter=function(self) self:_update_title_buttons_disable_status() end,
        _title_button_widgets={{content={layout_name="deus_twitch",button_hotspot={}}},
            {content={layout_name="deus_custom",button_hotspot={}}}}}
    function deus_panel:_update_title_buttons_disable_status()
        for _,w in ipairs(self._title_button_widgets) do
            w.content.button_hotspot.disable_button=true
            w.is_layout_disabled=true
        end
        return 903
    end
    StartGameWindowDeusPanel=deus_panel
    game_mode_window={_game_mode_widgets={
        {content={layout_name="twitch",disabled=true,button_hotspot={disable_button=true}}},
        {content={layout_name="adventure",disabled=false,button_hotspot={disable_button=false}}},
    }}
    function game_mode_window:create_ui_elements()
        self._game_mode_widgets[1].content.disabled=true
    end
    function game_mode_window:update() end
    StartGameWindowGameMode=game_mode_window
end
BackendManagerPlayFab={get_twitch_app_access_token=function()return backend_token end,
    get_interface=function(_,name)return name=="live_events" and live_events or nil end}
PlayFabMirrorBase={get_twitch_app_access_token=const(false)}
requests,posts,chats,chat_rpcs,rpcs,applied,dropped,events,unlocks={},{},{},{},{},{},{},{},{}
Irc={SYSTEM_MSG=9}
PEER_ID_TO_CHANNEL={peer2=202,peer3=203}
RPC={rpc_chat_message=function(ch,cid,sender,lid,msg,params,loc,loc_p,is_sys,pop,is_dev,mtype)
    chat_rpcs[#chat_rpcs+1]={ch=ch,cid=cid,sender=sender,lid=lid,msg=msg,params=params,
        loc=loc,loc_p=loc_p,is_sys=is_sys,pop=pop,is_dev=is_dev,mtype=mtype}
end}
local curl={_curl={OPT_SSL_OPTIONS=54,SSLOPT_NO_REVOKE=2}}
function curl:get(url,h,cb,ud,opts)
    requests[#requests+1]={url=url,h=h,cb=cb,ud=ud,opts=opts}
end
function curl:post(url,body,h,cb,ud,opts)
    posts[#posts+1]={url=url,body=body,h=h,cb=cb,opts=opts}
end
function respond(req,data,status) req.cb(true,status or 200,{},data,req.ud) end
IRCManager={connect=function(self,u,p,settings,cb) self.settings=settings;if cb then cb(true) end end}
TwitchManager={_connected=false,_connecting=false,_rest_interface=curl,locked_breed_packages={}}
t=TwitchManager
function t:connect(name) return "native",name end
function t:disconnect() self._connected=false; self._connecting=false end
function t:cb_request_twitch_access_token(token)
    self._num_retries=self._num_retries+1
    if token then self:connect(self._twitch_user_name,self._connection_failure_callback,self._connection_success_callback,true)
    else self._connecting=false; if self._connection_failure_callback then self._connection_failure_callback("failed") end end
end
function t:update(dt,now)
    if self._should_retry and now>=self._next_retry_time then
        self._should_retry=false
        local live=Managers.backend:get_interface("live_events")
        live:request_twitch_app_access_token(function(v) self:cb_request_twitch_access_token(v) end)
    end
end
function t:cb_on_user_info_received(ok,status,h,body)
    if not ok or status==401 then
        if (self._num_retries or 0)<6 then
            self._should_retry=true
            self._next_retry_time=(main_time or 0)+5
            return
        end
    end
    if status~=200 then self._connecting=false;return end
    local u=cjson.decode(body).data[1]
    if self._connection_success_callback then self._connection_success_callback(u) end
    self._rest_interface:get("https://api.twitch.tv/helix/streams?user_id="..u.id,self._headers,
        function(_,_,_,json)
            local channel=cjson.decode(json).data[1].user_login
            Managers.irc:connect(nil,nil,{address="irc.chat.twitch.tv",port=6667,channel_name="#"..channel},
                function(v) self._connected=v;self._connecting=false end)
        end,{"User Data",u.login},{})
end
function t:_handle_results(results) native=(native or 0)+1;return "native" end
alive_calls=0
Unit={alive=function(u) alive_calls=alive_calls+1;error("unsafe native alive check") end,
      local_rotation=const("rotation"),get_data=function(u,k)return u[k] end}
ScriptUnit={has_extension=function(unit,key)return unit[key] end}
POSITION_LOOKUP={}
ALIVE=POSITION_LOOKUP
local vector_mt={}
function vector_mt.__add(a,b)
    if type(a)=="string" then a={tonumber(a:match("pos(%d+)")),0,0} end
    return Vector3(a[1]+b[1],a[2]+b[2],a[3]+b[3])
end
Vector3=setmetatable({},{__call=function(_,x,y,z) return setmetatable({x,y,z},vector_mt) end})
Quaternion={identity=const("identity")}
NetworkUtils={network_safe_position=function(p)return p[3]<100 end}
sounds={}
WwiseWorld={trigger_event=function(world,sound)sounds[#sounds+1]={world,sound}end}
CharacterStateHelper={stop_weapon_actions=function(inv,reason)inv.stopped=reason end}
LevelSettings={bridge={display_name="战场"},celebration={hub_level=true}}
local gm={level_key=function()return level end,game_mode_key=function()return mode end,
          _mutator_handler={mutators=function() return mutations or {} end}}
level,mode="bridge","adventure"
conflict={pacing={get_pacing_intensity=const(80)},alive_bosses=function()return bosses or {} end,
          has_horde=const(true),alive_specials_count=const(5),boss_event_running=const(false),
          main_path_completion=const(.8)}
local tx={}
function tx:send_rpc(...) rpcs[#rpcs+1]={...} end
tx.send_rpc_clients=tx.send_rpc
local systems={
    buff_system={add_buff=function(_,u,name,src,server)
        assert(src==u and server==false);applied[#applied+1]={u.index,name}
    end},
    pickup_system={rpc_spawn_pickup_with_physics=function(_,channel,id,pos,rot,kind)
        dropped[#dropped+1]={id,pos,rot,kind}
    end},
}
net={is_server=true,network_transmit=tx}
mechanism={get_hub_level_key=const("special_castle"),get_deus_run_controller=function()return controller end}
Managers={state={network=net,game_mode=gm,conflict=conflict,entity={system=function(_,key)return systems[key]end},
    event={trigger=function(_,...)events[#events+1]={...} end},difficulty={get_difficulty=const("cataclysm")},
    unit_storage={go_id=function(_,u)return u.index+100 end}},
    twitch=t,irc=IRCManager,curl=curl,backend=BackendManagerPlayFab,
    account={offline_mode=const(true)},player={human_and_bot_players=function()return players end},
    level_transition_handler={enemy_package_loader={unlock_breed_package=function(_,key)table.insert(unlocks,key) end}},
    mechanism={game_mechanism=const(mechanism)},chat={my_peer_id="peer1",
        channel_members=function(_,cid) return cid==1 and {"peer1","peer2","peer3"} or {} end,
        add_local_system_message=function(_,cid,text,pop)
            assert(cid==1 and pop==true);chats[#chats+1]=text end,
        send_chat_message=function(_,channel,lid,text)
            assert(channel==1 and lid==1);chats[#chats+1]=text end}}
NetworkLookup={equipment_slots={slot_healthkit=4},item_names={kit=2},weapon_skins={["n/a"]=15},
    pickup_names={first_aid_kit=33},pickup_spawn_types={dropped=7},
    twitch_vote_templates={none=44},twitch_rpc_types={rpc_finish_twitch_vote=56}}
Managers.world={world=function(_,name)return name end,wwise_world=function(_,world)return "audio:"..world end}
AllPickups={}
ItemMasterList={}
gift_names={"first_aid_kit","healing_draught","damage_boost_potion","speed_boost_potion",
            "cooldown_reduction_potion","frag_grenade_t1","fire_grenade_t1"}
for i,pickup in ipairs(gift_names) do
    local slot=i<=2 and "slot_healthkit" or i<=5 and "slot_potion" or "slot_grenade"
    local item=i==1 and "kit" or "item_"..pickup
    local sid=i<=2 and 4 or i<=5 and 5 or 6
    NetworkLookup.equipment_slots[slot]=sid
    NetworkLookup.equipment_slots[sid]=slot
    NetworkLookup.item_names[item]=i+1
    NetworkLookup.item_names[i+1]=item
    NetworkLookup.pickup_names[pickup]=i+32
    AllPickups[pickup]={slot_name=slot,item_name=item,pickup_sound_event="pickup_"..pickup}
    ItemMasterList[item]={name=item,pickup_data={pickup_name=pickup}}
end
TwitchVoteTemplates={twitch_give_first_aid_kit={text="vote_med",cost=-100},
    twitch_health_degen={text="流血",cost=100,breed_name="test_breed"}}
function vote(n,template)
    local v={vote_type="multiple_choice",activated=true,vote_key=n,timer=5,vote_templates={template},
        show_vote_ui=true,options={6,0,0,0,0}}
    t._current_vote=v
    return v
end
function make_team(n)
    for _,p in ipairs(players or {}) do if p.player_unit then ALIVE[p.player_unit]=nil end end
    players={}
    for i=1,n do
        local slots={slot_ranged={right_unit_1p={ammo_system={total_remaining_ammo=const(3),max_ammo=const(12)}}}}
        local inv={get_slot_data=function(_,key)return slots[key] end,
            equipment=const({slots=slots}),ammo_percentage=const(.6),slots=slots,
            can_store_additional_item=function(self)return self.storable end,
            add_equipment=function(_,key,data)assert(not slots[key]);slots[key]=data end,
            store_additional_item=function(self,key,data)self.stored=data end,
            get_wielded_slot_name=function(self)return self.wielded end,
            wield=function(self,slot)self.switched={slot,self.stopped}end}
        local unit={index=i,inventory_system=inv,status_system={is_dead=const(false),
            is_knocked_down=function(s)return s.downed end,is_wounded=const(false)},
            health_system={current_permanent_health_percent=const(1-i*.08),current_temporary_health_percent=const(.12)},
            buff_system={active_buffs=const({})}}
        POSITION_LOOKUP[unit]="pos"..i
        players[i]={player_unit=unit,peer_id="peer"..i,remote=i~=1 and i~=4,bot_player=i==4,local_player=i==1,
            profile_index=const(i<=3 and 1 or i<=5 and 2 or 3),local_player_id=const(1),
            unique_id=const("id"..i),name=const("玩家"..i),career_name=const("career"..i),network_id=const("peer"..i)}
    end
end
make_team(8)

-- Native UI shape: four initial slots and a centered result portrait. Keep
-- texture_size and base_size aliased here to catch feedback between frames.
SPProfiles={}
for i=1,5 do
    local careers={}
    for k=1,4 do careers[k]={portrait_image="hero"..i.."_job"..k} end
    SPProfiles[i]={display_name=({"elf","dwarf","man","four","five"})[i],careers=careers}
end
function set_heroes(profiles)
    make_team(#profiles)
    for i,profile in ipairs(profiles) do
        players[i].profile_index=const(profile)
        players[i].career_index=const((i-1)%4+1)
        players[i].local_player=i==1
    end
end
local function widget()
    return {offset={0,0,0},content={},style={}}
end
function four_slots()
    local w={timer=widget(),vote_icon=widget(),vote_text=widget()}
    for i=1,4 do
        local hero=widget()
        local size={68.8,86.4}
        hero.content.portrait="unit_frame_portrait_default"
        hero.style.mask={texture_size=size,base_size=size}
        w["hero_"..i]=hero
        w["hero_glow_"..i]=widget()
        w["hero_vote_"..i]=widget()
        w["vote_input_rect_"..string.char(96+i)]=widget()
    end
    return w
end
TwitchVoteUI={}
function TwitchVoteUI:_show_multiple_choice_vote()
    self._widgets=four_slots()
    self.initial=self._widgets
    self:_play_multiple_vote_start()
end
function TwitchVoteUI:_play_multiple_vote_start() self.started=(self.started or 0)+1 end
function TwitchVoteUI:_play_timer_sfx(left) self.sfx=left end
function TwitchVoteUI:_update_multiple_votes_ui()
    for i=1,4 do assert(self._widgets["hero_"..i]) end
    return "native"
end
function TwitchVoteUI:_show_multiple_choice_result()
    local w={winner_portrait=widget(),winner_text=widget(),result_text=widget(),result_icon=widget()}
    self._widgets=w
    self.ended=(self.ended or 0)+1
    self._result_timer=3
    w.result_icon.content.texture_id=self._vote_result.vote_template.texture_id
    w.result_text.content.text=self._vote_result.vote_template.text
    w.winner_text.content.text="native"
    w.winner_portrait.content.portrait="wrong_career"
    w.winner_portrait.style.portrait={offset={-34.4,-43.2,2},texture_size={68.8,86.4}}
end
function new_ui(key)
    local tpl={text="测试标题",texture_id="icon"}
    local active={vote_key=key,inputs={"#A","#B","#C","#D","#E"},timer=4.3,vote_percentages={},vote_template=tpl}
    return setmetatable({_active_vote=active,_vote_result={vote_key=key,vote_template=tpl,winning_index=1}},
                        {__index=TwitchVoteUI})
end
