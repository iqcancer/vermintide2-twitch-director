local mod=get_mod("mutitwitch")
local B=mod.bridge
local call,try=B.call,B.try
local buffs={
    twitch_health_degen="twitch_health_degen",
    twitch_vote_activate_root="twitch_vote_buff_root",
    twitch_vote_hemmoraghe="twitch_vote_buff_hemmoraghe",
    twitch_vote_infinite_bombs="twitch_vote_buff_infinite_bombs",
    twitch_vote_invincibility="twitch_vote_buff_invincibility",
}
local items={}
for _,name in ipairs({"first_aid_kit","healing_draught","damage_boost_potion","speed_boost_potion",
                      "cooldown_reduction_potion","frag_grenade_t1","fire_grenade_t1"}) do
    items["twitch_give_"..name]=name
end

local function send(obj,method,...)
    if not obj or type(obj[method])~="function" then return false end
    local ok,result=pcall(obj[method],obj,...)
    return ok and result~=false
end

local function utf8_clip(s,limit)
    if #s<=limit then return s end
    local i=limit
    while i>0 and s:byte(i)>=128 and s:byte(i)<192 do i=i-1 end
    if i>0 and s:byte(i)>=192 then i=i-1 end
    return s:sub(1,i)
end

function B.send_system_broadcast(text)
    if type(text)~="string" or text=="" then return false end
    -- Sanitize control chars, color markup, and leading slash before system broadcast.
    text=text:gsub("[%c]"," "):gsub("{#[^}]*}",""):gsub("^%s*/","／")
    if text:sub(1,12)~="【导演】" and text:sub(1,10)~="[Director]" then
        text="【导演】"..text
    end
    text=utf8_clip(text,240)
    local chat=B.managers().chat
    if not chat then mod:echo("%s",text); return true end
    local rpc=rawget(_G,"RPC")
    local peer_map=rawget(_G,"PEER_ID_TO_CHANNEL")
    local irc_enum=rawget(_G,"Irc")
    local sys_type=irc_enum and irc_enum.SYSTEM_MSG or 0
    local my_peer=chat.my_peer_id or (rawget(_G,"Network") and try(Network.peer_id)) or "0"
    local sent_any=false
    if rpc and type(rpc.rpc_chat_message)=="function" and type(peer_map)=="table" then
        local peers,seen={},{}
        local members=call(chat,"channel_members",1)
        if type(members)=="table" then
            for _,p in pairs(members) do
                if p and p~=my_peer and not seen[p] then seen[p]=true; peers[#peers+1]=p end
            end
        end
        local humans=call(B.managers().player,"human_players")
        if type(humans)=="table" then
            for _,pl in pairs(humans) do
                local p=pl and (pl.peer_id or call(pl,"network_id"))
                if p and p~=my_peer and not seen[p] then seen[p]=true; peers[#peers+1]=p end
            end
        end
        for _,peer in ipairs(peers) do
            local ch=peer_map[peer]
            if ch then
                local ok=pcall(rpc.rpc_chat_message,ch,1,my_peer,0,text,{},false,false,true,true,false,sys_type)
                if ok then sent_any=true end
            end
        end
    end
    if not sent_any then
        local nh=call(B.managers().mechanism,"network_handler")
        local mh=call(nh,"get_match_handler")
        if mh and type(mh.send_rpc_others)=="function" then
            pcall(mh.send_rpc_others,mh,"rpc_chat_message",1,my_peer,0,text,{},false,false,true,true,false,sys_type)
        end
    end
    if not send(chat,"add_local_system_message",1,text,true) then mod:echo("%s",text) end
    return true
end

function B.announce(key,text)
    if B.spoken[key] or not B.active() or not B.host() or not B.setting("broadcast_chat",true)
       or not B.server_broadcast or type(text)~="string" or text=="" then return end
    B.spoken[key]=true
    B.send_system_broadcast(text)
end

local function winner(manager,results,roster)
    local best,ties=-1,{}
    local present={}
    for _,r in ipairs(roster) do present[r.data.profile_index]=true end
    for i=1,5 do
        local n=tonumber((results.options or {})[i]) or 0
        if present[i] and call(manager,"_valid_player_index",i)~=false then
            if n>best then best,ties=n,{i}
            elseif n==best then ties[#ties+1]=i end
        end
    end
    return #ties>0 and ties[math.random(#ties)] or 1
end

local function select_players(roster,decision,index)
    local live,chosen,used={},{},{}
    local limit=#roster>4 and #roster>=B.threshold() and 2 or 1
    for _,row in ipairs(roster) do
        if row.unit and row.data.alive and not row.data.downed then live[row.data.player_id]=row end
    end
    local function take(row)
        if row and #chosen<limit and not used[row.unit] then
            chosen[#chosen+1]=row
            used[row.unit]=true
        end
    end
    for _,id in ipairs(decision.target_player_ids or {}) do take(live[tostring(id)]) end
    local same,other={},{}
    for _,row in ipairs(roster) do
        if live[row.data.player_id] and not used[row.unit] then
            local pool=row.data.profile_index==index and same or other
            pool[#pool+1]=row
        end
    end
    for _,pool in ipairs({same,other}) do
        while #chosen<limit and #pool>0 do take(table.remove(pool,math.random(#pool))) end
    end
    return chosen
end

local function safe_position(unit)
    local pos=(rawget(_G,"POSITION_LOOKUP") or {})[unit]
    local vector=rawget(_G,"Vector3")
    if not pos or not vector then return pos end
    -- Stingray Vector3 can be a callable table.
    local raised=try(function() return pos+vector(0,0,1.5) end)
    if not raised then return pos end
    local check=(rawget(_G,"NetworkUtils") or {}).network_safe_position
    if check and not try(check,raised) then return pos end
    return raised
end

local function live(row)
    return row.data.alive and row.player.player_unit==row.unit and B.unit_alive(row.unit)
end

local function giver_go(roster,target,storage)
    local fallback
    for _,row in ipairs(roster) do
        if row.unit~=target.unit and live(row) then
            local go=call(storage,"go_id",row.unit)
            if go and not row.player.remote and not row.player.bot_player then return go end
            fallback=fallback or go
        end
    end
    return fallback
end

-- Local RPC channel 0 has no peer ID. Mirror the native owner feedback
-- directly, after the item has been granted, without queueing a local RPC.
local function local_feedback(row,inv,settings,item,key)
    if row.player.bot_player then return end
    local sound=settings.pickup_sound_event
    if sound then
        local worlds=B.managers().world
        local world=inv._world or call(worlds,"world","level_world")
        local audio=world and call(worlds,"wwise_world",world)
        if audio then try((rawget(_G,"WwiseWorld") or {}).trigger_event,audio,sound) end
    end
    if live(row) then
        call(B.state().event,"trigger","give_item_feedback","mutitwitch_"..key.."_"..item,row.player,item)
    end
end

local function drop(unit,pickup,pos)
    if not pos or not B.unit_alive(unit) then return false end
    local system=call(B.state().entity,"system","pickup_system")
    local names=NetworkLookup.pickup_names
    local kind=NetworkLookup.pickup_spawn_types.dropped
    local rot=try((rawget(_G,"Quaternion") or {}).identity) or try(Unit.local_rotation,unit,0)
    if rot and names[pickup] and kind then
        return send(system,"rpc_spawn_pickup_with_physics",nil,names[pickup],pos,rot,kind)
    end
end
local function give(row,pickup,roster,key)
    local state,unit=B.state(),row.unit
    local tx=state.network.network_transmit
    local settings=AllPickups[pickup]
    local slot,item=settings.slot_name,settings.item_name
    local sid,iid=NetworkLookup.equipment_slots[slot],NetworkLookup.item_names[item]
    local go=call(state.unit_storage,"go_id",unit)
    local pos=safe_position(unit)
    if row.player.remote then
        local peer=call(row.player,"network_id")
        if peer and go and sid and iid and pos then
            -- The owner handles storage, feedback and full-slot physics.
            local giver=giver_go(roster,row,state.unit_storage) or go
            return tx:send_rpc("rpc_give_equipment",peer,giver,go,sid,iid,pos)~=false
        end
        return drop(unit,pickup,pos)
    end
    local inv=B.ext(unit,"inventory_system")
    local data=ItemMasterList[item]
    if not inv or not data then return drop(unit,pickup,pos) end
    local occupied,known=B.slot(inv,slot)
    if not known then return drop(unit,pickup,pos) end
    if occupied then
        if not call(inv,"can_store_additional_item",slot) or not send(inv,"store_additional_item",slot,data) then
            return drop(unit,pickup,pos)
        end
    else
        -- Never destroy or replace an existing item, even on a host-owned bot.
        local skin=(NetworkLookup.weapon_skins or {})["n/a"]
        if not go or not sid or not iid or not skin or not send(inv,"add_equipment",slot,data) then
            return drop(unit,pickup,pos)
        end
        send(tx,"send_rpc_clients","rpc_add_equipment",go,sid,iid,skin)
        if call(inv,"get_wielded_slot_name")==slot then
            try((rawget(_G,"CharacterStateHelper") or {}).stop_weapon_actions,inv,"picked_up_object")
            send(inv,"wield",slot)
        end
    end
    try(local_feedback,row,inv,settings,item,key)
    return true
end

local function apply(row,template,roster,key)
    if not live(row) then return false end
    if buffs[template] then
        local system=call(B.state().entity,"system","buff_system")
        return system:add_buff(row.unit,buffs[template],row.unit,false)~=false
    end
    return give(row,items[template],roster,key)
end

B.bind("TwitchManager","_handle_results",function(orig,self,results)
    local vote=self._current_vote or results
    local template=(vote.vote_templates or {})[1]
    if not B.host() or not (B.state().network or {}).is_server or vote.vote_type~="multiple_choice"
       or not (buffs[template] or items[template]) then return orig(self,results) end
    local id=results.vote_key or vote.vote_key
    local key=tostring(id)
    if B.finished[key]==vote then return end
    B.result_targets[key]=nil
    local d=B.decisions_by_vote_key[key] or {}
    if d.template_id and d.template_id~=template then d={} end
    local roster=B.roster()
    if #roster<=4 and not (d.target_player_ids and d.target_player_ids[1]) then return orig(self,results) end
    local net=B.state().network
    local none=NetworkLookup.twitch_vote_templates.none
    local finish=NetworkLookup.twitch_rpc_types.rpc_finish_twitch_vote
    if not none or not finish or not net.network_transmit then return orig(self,results) end
    local index=winner(self,results,roster)
    local targets=select_players(roster,d,index)
    local applied,names={},{}
    for _,row in ipairs(targets) do
        -- Snapshot the career before the delayed result screen or a disconnect.
        row.data.career_index=call(row.player,"career_index")
    end
    B.finished[key]=vote
    -- The engine runs cb_on_vote_complete after this hook. It needs the real ID.
    results.winning_template_name=template
    local loader=(B.managers().level_transition_handler or {}).enemy_package_loader
    for _,name in pairs(results.vote_templates or vote.vote_templates) do
        local breed=(TwitchVoteTemplates[name] or {}).breed_name
        if breed and self.locked_breed_packages and self.locked_breed_packages[breed] then
            if send(loader,"unlock_breed_package",breed) then self.locked_breed_packages[breed]=nil end
        end
    end
    local dev=rawget(_G,"Development")
    local disabled=dev and try(dev.parameter,"twitch_disable_result")
    if not disabled then
        for _,row in ipairs(targets) do
            local ok,success=pcall(apply,row,template,roster,key)
            if not ok then
                pcall(mod.warning,mod,"vote %s %s: %s",key,template,tostring(success):gsub("[%c]"," "):sub(1,140))
            elseif success then
                applied[#applied+1]=row
                names[#names+1]=row.data.name
            end
        end
    end
    local displayed=#applied>0 and applied or targets
    local ui_index=displayed[1] and displayed[1].data.profile_index or index
    B.result_targets[key]=displayed
    if results.show_vote_ui then send(B.state().event,"trigger","finish_vote_ui",id,ui_index) end
    -- Peers must close their vote without invoking the profile-wide on_success.
    send(net.network_transmit,"send_rpc_clients","rpc_update_twitch_vote",finish,id,"",ui_index,none)
    if not disabled then
        local who=#names>0 and table.concat(names,"、") or mod:localize("no_target")
        B.announce(key,mod:localize("announce",B.title(template),who,d.comment or mod:localize("fallback")))
    end
end,true)

-- Work only on initialized widgets. Native mask.base_size and texture_size
-- can initially alias the same array, so isolate the animated size as well.
local function clone(value,seen)
    if type(value)~="table" then return value end
    seen=seen or {}
    if seen[value] then return seen[value] end
    local copy={}
    seen[value]=copy
    for k,v in pairs(value) do copy[k]=clone(v,seen) end
    local mt=getmetatable(value)
    if type(mt)=="table" then setmetatable(copy,mt) end
    return copy
end

local function portrait(row)
    local data=row.data
    local profile=(rawget(_G,"SPProfiles") or {})[data.profile_index]
    local careers=profile and profile.careers or {}
    local career=careers[data.career_index or call(row.player,"career_index")]
    if not career and data.career and data.career~="" then
        for _,candidate in pairs(careers) do
            if candidate.name==data.career then career=candidate; break end
        end
    end
    local image=career and career.portrait_image
    if type(image)=="string" and image~="" then return image end
end

local function representatives()
    local best,slots={},{}
    for _,row in ipairs(B.roster()) do
        local p,data=row.player,row.data
        local image=try(portrait,row)
        local local_human=p.local_player or (p.remote==false and not p.bot_player)
        local rank=(data.alive and 4 or 0)+(local_human and 2 or 0)+(image and 1 or 0)
        local idx=data.profile_index
        if not best[idx] or best[idx].rank<rank then
            best[idx]={profile=idx,image=image,rank=rank}
        end
    end
    for i=1,5 do
        if best[i] then slots[#slots+1]=best[i] end
    end
    return slots
end

-- VMF can switch the native four-slot update back on during a vote.
local original_widgets=setmetatable({},{__mode="k"})
function B.restore_vote_widgets()
    for ui,pair in pairs(original_widgets) do
        if ui._widgets==pair.current then ui._widgets=pair.original end
        original_widgets[ui]=nil
    end
end

local function show_choices(ui,started)
    local vote,original=ui._active_vote,ui._widgets
    if not vote or not original or not B.in_game or B.now<B.ready_at then return end
    local slots=representatives()
    local widgets={}
    for k,w in pairs(original) do widgets[k]=w end
    for i=1,5 do
        local slot=slots[i]
        local src=i==5 and 1 or i
        local function put(prefix,letter)
            local key=prefix..(letter and string.char(96+i) or i)
            local source=prefix..(letter and string.char(96+src) or src)
            local w=slot and clone(original[source]) or nil
            if w and i==5 then
                w.offset=w.offset or {0,0,0}
                w.offset[1]=(w.offset[1] or 0)-96
            end
            widgets[key]=w
            return w
        end
        local hero=put("hero_")
        local glow=put("hero_glow_")
        local label=put("hero_vote_")
        put("vote_input_rect_",true)
        if slot then
            local c=hero.content
            c.profile_index=slot.profile
            c.visible=slot.image~=nil
            if slot.image then
                c.portrait=slot.image.."_twitch"
                c.masked_portrait=slot.image.."_masked"
            end
            local mask=hero.style.mask
            mask.texture_size=clone(mask.texture_size or mask.base_size)
            mask.texture_size[2]=0
            glow.content.visible=false
            label.content.text=(vote.inputs or {})[slot.profile] or "#"..string.char(64+slot.profile)
        end
    end
    -- An incomplete career can abort the native function after UIWidget.init.
    if not started then
        local tpl=vote.vote_template or {}
        if widgets.vote_icon then widgets.vote_icon.content.texture_id=tpl.texture_id end
        if widgets.vote_text then widgets.vote_text.content.text=tpl.text end
        call(ui,"_play_multiple_vote_start")
    end
    original_widgets[ui]={current=widgets,original=original}
    ui._widgets=widgets
end

B.bind("TwitchVoteUI","_show_multiple_choice_vote",function(orig,self,...)
    local ok,result=pcall(orig,self,...)
    try(show_choices,self,ok)
    if ok then return result end
end)

local function update_choices(ui)
    local vote,w=ui._active_vote,ui._widgets
    if not vote or not w then return end
    local highest,leader=0,0
    for i=1,5 do
        local hero=w["hero_"..i]
        if hero then
            local pct=(vote.vote_percentages or {})[hero.content.profile_index] or 0
            local mask=hero.style.mask
            mask.texture_size[2]=mask.base_size[2]*math.min(1,math.max(0,pct))
            if pct>highest then highest,leader=pct,i end
        end
    end
    for i=1,5 do
        local glow=w["hero_glow_"..i]
        if glow then glow.content.visible=i==leader end
    end
    local left=math.abs(math.ceil(vote.timer or 0))
    if w.timer then w.timer.content.text=left end
    call(ui,"_play_timer_sfx",left)
end

B.bind("TwitchVoteUI","_update_multiple_votes_ui",function(_,self)
    try(update_choices,self)
end,true)

local function show_result(ui,started)
    local result,w=ui._vote_result,ui._widgets
    local rows=result and B.result_targets[tostring(result.vote_key)]
    if not rows or not rows[1] or not w then return end
    local names={}
    for i,row in ipairs(rows) do names[i]=row.data.name end
    w.winner_text.content.text=table.concat(names,"、")
    w.winner_portrait_2=nil
    if not started then
        local tpl=result.vote_template or {}
        if w.result_icon then w.result_icon.content.texture_id=tpl.texture_id end
        if w.result_text then w.result_text.content.text=tpl.text end
        ui._result_timer=3
    end
    local first=try(portrait,rows[1])
    local second=rows[2] and try(portrait,rows[2])
    local frame=w.winner_portrait
    frame.content.portrait=first or second or frame.content.portrait
    frame.content.visible=not not (first or second)
    if not first or not second then return end
    -- Center-aligned 96px node at x=48 has its left edge at x=0.
    -- The portrait pass draws around that origin (-width/2), not x=48.
    local other=clone(frame)
    other.content.portrait=second
    local left=clone(frame.offset or {0,0,0})
    local right=clone(left)
    left[1],right[1]=(left[1] or 0)-56,(right[1] or 0)+56
    frame.offset,other.offset=left,right
    w.winner_portrait_2=other
end

B.bind("TwitchVoteUI","_show_multiple_choice_result",function(orig,self,...)
    local ok,result=pcall(orig,self,...)
    original_widgets[self]=nil
    try(show_result,self,ok)
    if ok then return result end
end)
