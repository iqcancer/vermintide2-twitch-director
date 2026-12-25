local mod=get_mod("mutitwitch")
local B=mod.bridge
local call,try=B.call,B.try
local function array(t) if #t>0 then return t end end
local function list(t) return type(t)=="table" and t or {} end
local function clamp(n,max)
    if type(n)~="number" or n~=n then return 0 end
    return math.max(0,math.min(n,max or 1))
end
local function translated(key,fallback)
    if key then return try(rawget(_G,"Localize"),key) or key end
    return fallback
end
local function unit_alive(unit)
    if not unit then return false end
    -- ALIVE aliases POSITION_LOOKUP: entries are Vector3s, not booleans.
    -- Fail closed during teardown; never pass a stale handle to Unit.alive.
    local alive_tbl=rawget(_G,"ALIVE") or rawget(_G,"POSITION_LOOKUP")
    return type(alive_tbl)=="table" and not not alive_tbl[unit]
end
B.unit_alive=unit_alive
local function valid_go(game,go_id)
    if not game or not go_id then return false end
    local net_game=call(B.state().network,"game")
    if net_game and game~=net_game then return false end
    local gs=rawget(_G,"GameSession")
    if gs and type(gs.game_object_exists)=="function" then
        return try(gs.game_object_exists,game,go_id)==true
    end
    return true
end
function B.ext(unit,system)
    local api=rawget(_G,"ScriptUnit")
    if not api or not unit then return nil end
    local ext=try(api.has_extension or api.extension,unit,system)
    if ext==true then return try(api.extension,unit,system) end
    return ext
end

local disabled_checks={"is_disabled","is_pounced_down","is_grabbed_by_pack_master","is_grabbed_by_corruptor",
                       "is_grabbed_by_chaos_spawn","is_ledge_hanging","get_is_ledge_hanging"}
local function inspect(player,key)
    local index=call(player,"profile_index")
    if type(index)~="number" or index<1 or index>5 or index%1~=0 then return end
    local peer=tostring(player.peer_id or call(player,"network_id") or key)
    local lid=tonumber((call(player,"local_player_id"))) or 1
    local id=tostring(call(player,"unique_id") or (peer..":"..lid))
    local unit=player.player_unit
    local is_alive=unit_alive(unit)
    local status=is_alive and B.ext(unit,"status_system") or nil
    local dead=not is_alive or call(status,"is_dead")
    local disabled=status and status.is_ledge_hanging==true
    for _,method in ipairs(disabled_checks) do
        if call(status,method) then disabled=true; break end
    end
    local profile=(rawget(_G,"SPProfiles") or {})[index] or {}
    local p={player_id=id, name=tostring(call(player,"name") or id),profile_index=index,
        hero=profile.display_name or "",career=call(player,"career_name") or "",
        alive=not dead, dead=not not dead,downed=not not (call(status,"is_knocked_down") or call(status,"is_downed")),
        disabled=not not disabled,wounded=not not call(status,"is_wounded")}
    return {player=player,unit=unit,peer=peer,lid=lid,data=p}
end

function B.roster()
    local pm=B.managers().player
    local players=call(pm,"human_and_bot_players") or call(pm,"players")
    local rows,seen={},{}
    for k,player in pairs(list(players)) do
        local row=try(inspect,player,k)
        if row and not seen[row.data.player_id] then
            rows[#rows+1]=row
            seen[row.data.player_id]=true
        end
    end
    table.sort(rows,function(a,b)
        if a.data.profile_index~=b.data.profile_index then return a.data.profile_index<b.data.profile_index end
        if a.peer~=b.peer then return a.peer<b.peer end
        if a.lid~=b.lid then return a.lid<b.lid end
        return a.data.player_id<b.data.player_id
    end)
    while #rows>16 do table.remove(rows) end
    return rows
end

function B.slot(inv,slot)
    if not inv then return nil,false end
    local ok,data=pcall(inv.get_slot_data,inv,slot)
    if ok and data then return data,true end
    local equipment=call(inv,"equipment")
    if equipment and equipment.slots then return equipment.slots[slot],true end
    return nil,ok
end
local function item_name(slot)
    if type(slot)=="string" then return slot end
    if not slot then return "" end
    local item=slot.item_data or slot
    return item.name or (slot.item_template or item.item_template or {}).name or ""
end
local function book(p,data)
    local name=item_name(data)
    local item=type(data)=="table" and (data.item_data or data)
    local utils=rawget(_G,"BackendUtils")
    local tpl=item and ((data.item_template or item.item_template) or (utils and try(utils.get_item_template,item)))
    local template=tpl and tpl.name
    if name=="wpn_side_objective_tome_01" or template=="wpn_side_objective_tome_01" then p.has_tome=true end
    if name=="wpn_grimoire_01" or template=="wpn_grimoire_01" then p.has_grimoire=true end
end
local function ammunition(inv,remote)
    if remote then
        if inv and (inv._game or inv._game_object_id) and not valid_go(inv._game,inv._game_object_id) then return nil end
        local n=call(inv,"ammo_percentage")
        if type(n)=="number" and n>=0 then return clamp(n) end
        return nil
    end
    local weapon=B.slot(inv,"slot_ranged")
    if not weapon then return nil end
    local ammo=B.ext(weapon.right_unit_1p,"ammo_system") or B.ext(weapon.left_unit_1p,"ammo_system")
    local current,maximum=call(ammo,"total_remaining_ammo"),call(ammo,"max_ammo")
    if not current then current,maximum=call(inv,"current_ammo_status","slot_ranged") end
    if current and maximum and maximum>0 then return clamp(current/maximum) end
end
local important={"twitch","potion","mutator","curse","grimoire","invinc","invul","heal","regen","bleed","blood","hemmor","deus"}
local function buffs(unit)
    local values,n=call(B.ext(unit,"buff_system"),"active_buffs")
    local result,seen={},{}
    for key,value in pairs(list(values)) do
        local b=list(value)
        local name=type(value)=="string" and value or b.name or b.template_name or list(b.template).name
            or (type(key)=="string" and key)
        if type(name)=="string" and not seen[name] and not b.removed and b.active~=false and
            (not n or type(key)~="number" or key<=n) then
            for _,part in ipairs(important) do
                if name:find(part,1,true) then
                    seen[name]=true
                    result[#result+1]=name
                    break
                end
            end
        end
    end
    table.sort(result,function(a,b)
        local x,y=a:sub(1,7)=="twitch_",b:sub(1,7)=="twitch_"
        if x~=y then return x end
        return a<b
    end)
    while #result>24 do table.remove(result) end
    return array(result)
end
local function details(row)
    local p,unit=row.data,row.unit
    if not p.alive or not unit_alive(unit) then
        p.perm_hp_ratio,p.temp_hp_ratio=0,0
        p.slots,p.has_tome,p.has_grimoire={},false,false
        return
    end
    local hp,inv=B.ext(unit,"health_system"),B.ext(unit,"inventory_system")
    if hp and (not (hp.game or hp.health_game_object_id) or valid_go(hp.game,hp.health_game_object_id)) then
        p.perm_hp_ratio=clamp(call(hp,"current_permanent_health_percent"))
        p.temp_hp_ratio=clamp(call(hp,"current_temporary_health_percent"))
    else
        p.perm_hp_ratio,p.temp_hp_ratio=0,0
    end
    p.ammo_ratio=try(ammunition,inv,row.player.remote)
    p.buffs=try(buffs,unit)
    p.slots,p.has_tome,p.has_grimoire={},false,false
    local extra=call(inv,"get_additional_items_table") or (inv and inv._additional_items) or {}
    for _,key in ipairs({"healthkit","potion","grenade"}) do
        local slot="slot_"..key
        local data=B.slot(inv,slot)
        p.slots[key]=item_name(data)
        book(p,data)
        local saved=call(inv,"get_additional_items",slot) or extra[slot] or {}
        for _,item in pairs(list(saved.items or saved)) do book(p,item) end
    end
end

local function combat(conflict,mode)
    local bosses,mutators={},{}
    local units=call(conflict,"alive_bosses")
    for _,unit in pairs(list(units)) do
        if #bosses>=64 then break end
        if type(unit)=="string" then
            bosses[#bosses+1]=unit
        elseif unit_alive(unit) then
            local api=rawget(_G,"Unit")
            local breed=(api and try(api.get_data,unit,"breed")) or list(unit).breed or unit
            bosses[#bosses+1]=list(breed).name or (type(breed)=="string" and breed) or "boss"
        end
    end
    local handler=mode and mode._mutator_handler
    local all=call(handler,"mutators")
    for key,v in pairs(list(handler and handler._active_mutators or all)) do
        if #mutators>=64 then break end
        local name=type(key)=="string" and key or (type(v)=="string" and v or list(v).name)
        if name and v and list(v).active~=false and list(v).activated~=false and call(handler,"is_mutator_active",name)~=false then
            mutators[#mutators+1]=name
        end
    end
    return {alive_bosses=array(bosses) or (type(units)=="number" and units or 0),
        active_mutators=array(mutators),has_horde=not not (call(conflict,"has_horde") or call(conflict,"is_horde_alive")),
        alive_specials_count=math.floor(clamp(call(conflict,"alive_specials_count"),10000)),
        pacing_intensity=clamp(call(conflict and conflict.pacing,"get_pacing_intensity"),1000),
        boss_event_running=not not call(conflict,"boss_event_running")}
end
local function run_controller()
    return call(call(B.managers().mechanism,"game_mechanism"),"get_deus_run_controller")
end
-- The route screen has no player units. Use the same persistent state as
-- DeusMapDecisionView, without reading extensions or querying a game object.
local function map_roster(rc)
    local rows,seen={},{}
    for _,peer in ipairs(list(call(rc,"get_peers"))) do
        local id=tostring(peer)..":1"
        if not seen[id] and #rows<16 then
            local index,career=call(rc,"get_player_profile",peer,1)
            if type(index)~="number" or index<1 or index>5 or index%1~=0 then index=nil end
            local profile=(rawget(_G,"SPProfiles") or {})[index] or {}
            local job=list(profile.careers)[career]
            rows[#rows+1]={peer=peer,lid=1,data={player_id=id,name=call(rc,"get_player_name",peer) or id,
                profile_index=index,hero=profile.display_name or "",career=list(job).name or ""}}
            seen[id]=true
        end
    end
    table.sort(rows,function(a,b)return a.data.player_id<b.data.player_id end)
    return rows
end
local function map_details(row,rc)
    local p,peer,lid=row.data,row.peer,row.lid
    local state=call(rc,"get_player_health_state",peer,lid)
    p.health_state=state
    p.dead,p.alive,p.wounded=state=="dead",state~="dead",state=="wounded"
    p.downed,p.disabled=false,false
    local hp=call(rc,"get_player_health_percentage",peer,lid)
    p.perm_hp_ratio=p.dead and 0 or clamp(hp or 1)
    p.temp_hp_ratio=0
    local ammo=call(rc,"get_player_ranged_ammo",peer,lid)
    if type(ammo)=="number" and ammo>=0 then p.ammo_ratio=clamp(ammo) end
    p.slots,p.has_tome,p.has_grimoire={},false,false
    for _,key in ipairs({"healthkit","potion","grenade"}) do
        local item=call(rc,"get_player_consumable_"..key.."_slot",peer,lid)
        p.slots[key]=try(item_name,item) or ""
        try(book,p,item)
    end
end
local function is_shop(n)
    return n and (n.node_type=="shop" or n.level_type=="SHOP")
end
local function node_for(tpl,idx)
    local rc=run_controller()
    local graph,current=call(rc,"get_graph_data"),call(rc,"get_current_node")
    if not graph or not current or not tpl.level_name then return end
    local keys=list(current.next)
    local key=keys[idx]
    if not graph[key] or graph[key].base_level~=tpl.level_name then
        key=nil
        for _,candidate in ipairs(keys) do
            if graph[candidate] and graph[candidate].base_level==tpl.level_name then key=candidate; break end
        end
    end
    local n=graph[key]
    if not n then return end
    local mods,leads={},false
    for _,v in ipairs(list(n.minor_modifier_group)) do
        if type(v)=="string" then mods[#mods+1]=v end
    end
    for _,child in ipairs(list(n.next)) do
        if is_shop(graph[child]) then leads=true; break end
    end
    return {node_key=n.node_key or key,name=n.name or n.base_level,base_level=n.base_level,
        node_type=n.node_type,level_type=n.level_type,shop_type=n.shop_type or (is_shop(n) and n.base_level or nil),
        theme=n.theme,curse=n.curse,minor_modifier_group=array(mods),terror_event_power_up=n.terror_event_power_up,
        terror_event_power_up_rarity=n.terror_event_power_up_rarity,grant_random_power_up_count=n.grant_random_power_up_count,
        conflict_settings=n.conflict_settings,run_progress=n.run_progress,leads_to_shop=leads}
end
function B.title(id)
    local tpl=(rawget(_G,"TwitchVoteTemplates") or {})[id]
    return translated(tpl and tpl.text,id)
end
local function vote_data(v,profiles)
    local source=rawget(_G,"TwitchVoteTemplates") or {}
    local ids=v.vote_templates
    local options={}
    local result={activated=true,vote_key=v.vote_key,vote_type=v.vote_type,timer=math.max(0,v.timer or 0)}
    if v.vote_type=="multiple_choice" then
        local tpl=source[ids[1]]
        if not tpl then return end
        result.multiple_choice,result.shared_template_id=true,ids[1]
        result.text,result.native_cost=B.title(ids[1]),tpl.cost
        for i=1,5 do
            if profiles[i] then options[#options+1]={tag="#"..string.char(64+i)} end
        end
    elseif v.vote_type=="standard_vote" then
        for i=1,2 do
            local id=ids[i]
            local tpl=source[id]
            if not tpl then return end
            local opt={tag="#"..string.char(64+i),template_id=id,text=B.title(id),native_cost=tpl.cost}
            if id:find("^twitch_vote_deus_select_level_") then opt.deus_node=try(node_for,tpl,i) end
            options[i]=opt
        end
    end
    result.options=array(options)
    if result.options then return result end
end

local function snapshot(v)
    local level,keep=B.level_key,B.keep
    local state=B.state()
    local mode,conflict=state.game_mode,state.conflict
    local game=call(mode,"game_mode_key")
    local on_map=game=="map_deus" or level=="map_deus" or level=="dlc_morris_map"
    if on_map then conflict=nil end
    local settings=(rawget(_G,"LevelSettings") or {})[level] or {}
    local m={level_key=level,display_name=translated(settings.display_name,level),game_mode=game,
        difficulty=call(state.difficulty,"get_difficulty"),tomes=0,grimoires=0,
        progress=clamp(list(conflict and conflict.main_path_info).ahead_percent),
        is_deus=game=="deus" or on_map}
    local rc=m.is_deus and run_controller()
    if m.is_deus then
        local current=call(rc,"get_current_node") or {}
        m.theme,m.curse=current.theme,current.curse
        if on_map then m.progress=clamp(current.run_progress) end
    end
    local players,profiles={},{}
    local rows=B.roster()
    if on_map and #rows==0 then rows=map_roster(rc) end
    for _,row in ipairs(rows) do
        local p=row.data
        if on_map and not unit_alive(row.unit) then try(map_details,row,rc) else try(details,row) end
        if rc then
            local coins=call(rc,"get_player_soft_currency",row.peer)
            if type(coins)=="number" and coins>=0 and coins<math.huge then p.coins=math.floor(coins) end
        end
        players[#players+1]=p
        if p.profile_index then profiles[p.profile_index]=true end
        if p.has_tome then m.tomes=m.tomes+1 end
        if p.has_grimoire then m.grimoires=m.grimoires+1 end
        if not on_map and p.alive then m.progress=math.max(m.progress,clamp(call(conflict,"main_path_completion",row.unit))) end
    end
    B.map_name,B.player_count=m.display_name,#players
    return {in_keep=keep,map=m,combat=combat(conflict,mode),players=array(players),vote=v and vote_data(v,profiles) or nil}
end

local function current()
    local t=B.managers().twitch
    local v=t and t._current_vote
    if not B.keep and v and v.activated==true and type(v.vote_key)=="number" then return v end
end
local function sync(config)
    if type(config)~="table" then return end
    local n=config.multi_target_threshold
    if type(n)=="number" and n>=5 and n<=16 and n%1==0 then B.server_threshold=n end
    if type(config.mod_broadcast)=="boolean" then B.server_broadcast=config.mod_broadcast end
end
local function receive(request,ok,code,_,body)
    if B.flight~=request then return end
    B.flight=nil
    if not B.active() or not B.host() or request.generation~=B.generation then return end
    B.last_http,B.latency=code or "error",math.floor((B.now-request.time)*1000+.5)
    if not ok or code~=200 then B.hosts_until=nil; return end
    local data=try(cjson.decode,body)
    if type(data)~="table" or data.ok~=true then B.last_http="JSON"; return end
    sync(data.config)
    local d,v=data.decision,current()
    if type(d)~="table" or not v or v~=request.vote or d.vote_key~=v.vote_key or
        type(d.choice)~="string" or not d.choice:match("^#[A-E]$") then return end
    local key=tostring(v.vote_key)
    if B.finished[key] then return end
    if type(d.target_player_ids)~="table" then d.target_player_ids=nil end
    if type(d.comment)~="string" then d.comment=nil end
    if type(d.reason)~="string" then d.reason=nil end
    B.decisions_by_vote_key[key],B.last_decision=d,d
    if v.vote_type=="standard_vote" then B.announce(key,d.broadcast_text) end
end

function B.poll()
    if not B.in_game or not B.state().game_mode then return end
    if B.flight then
        if B.now-B.flight.time<8 then return end
        B.flight=nil
        B.last_http="timeout"
    end
    local m=B.managers()
    local base,mode=B.route()
    if not base or not m.curl or not m.curl.post then return end
    -- If DirectorClient isn't redirecting this hostname, don't send player data.
    if mode=="hosts" and B.now>=(B.hosts_until or 0) then
        if B.now>=(B.next_probe or 0) then B.ping(true) end
        return
    end
    local v=current()
    local key=v and tostring(v.vote_key)
    local changed=B.last_vote~=v or key~=B.last_key
    local interval=changed and .3 or (B.keep and 3 or 1)
    if B.last_sent and B.now-B.last_sent+1e-6<interval then return end
    if changed and key and B.finished[key]~=v then
        B.spoken[key],B.finished[key],B.decisions_by_vote_key[key]=nil,nil,nil
    end
    B.last_sent,B.last_key,B.last_vote=B.now,key,v
    local body=cjson.encode(snapshot(v))
    local headers={"Content-Type: application/json"}
    local request={time=B.now,generation=B.generation,vote=v,body=body,headers=headers}
    B.pinned=B.pinned or {}
    B.pinned[request]=request
    B.flight=request
    local function done(...)
        if B.pinned then B.pinned[request]=nil end
        if not pcall(receive,request,...) then B.last_http="callback" end
    end
    local ok,result=pcall(m.curl.post,m.curl,base.."/api/v2/mod/state",body,
        headers,done,{"MutiTwitch"},B.ssl(m.curl,mode))
    if not ok or result==false then
        if B.pinned then B.pinned[request]=nil end
        B.flight=nil; B.last_http="error"
    end
end

function B.ping(silent)
    local base,mode=B.route()
    if not base then return B.say("no_host") end
    local curl=B.managers().curl
    local start,epoch=B.now,B.generation
    local probe={}
    B.probe,B.next_probe=probe,start+8
    local function done(ok,code,_,body)
        if B.probe~=probe or epoch~=B.generation or not B.active() or not B.host() then return end
        local data=ok and code==200 and try(cjson.decode,body)
        local good=type(data)=="table" and data.ok==true and type(data.boot_id)=="string"
        if good then
            sync(data)
            if mode=="hosts" then B.hosts_until=B.now+60 end
        end
        if silent~=true then B.say("ping",good and "OK" or "FAIL",tostring(code),math.floor(1000*(B.now-start))) end
    end
    if not curl or not pcall(curl.get,curl,base.."/api/v2/mod/ping",{"Accept: application/json"},
                             done,{"MutiTwitch"},B.ssl(curl,mode)) then
        if silent~=true then B.say("failed") end
    end
end
