if not rawget(_G,"MODDED_REALM") then return end
local mod = get_mod("mutitwitch")
local B = {now=0, hooks={}, installed={}, server_threshold=7, server_broadcast=true, in_game=false, ready_at=0}
mod.bridge = B

function B.try(fn,...)
    if type(fn)=="function" then
        local ok,a,b=pcall(fn,...)
        if ok then return a,b end
    end
    return nil
end
function B.call(obj,key,...)
    if obj then return B.try(obj[key],obj,...) end
    return nil
end
function B.setting(key,default)
    local value=mod:get(key)
    if value==nil then return default end
    return value
end
function B.active()
    return rawget(_G,"MODDED_REALM") and mod:is_enabled() and not B.conflict
end
function B.managers() return rawget(_G,"Managers") or {} end
function B.state() return B.managers().state or {} end
function B.level()
    local m=B.managers()
    local gm=B.state().game_mode
    local key=B.call(gm,"level_key")
    if not key then return nil,false end
    local mechanism=B.call(m.mechanism,"game_mechanism")
    local hub=B.call(mechanism,"get_hub_level_key") or B.call(m.mechanism,"get_hub_level_key")
    local settings=(rawget(_G,"LevelSettings") or {})[key] or {}
    return key, type(key)=="string" and (key==hub or settings.hub_level==true or
        key:sub(1,9)=="inn_level" or key=="morris_hub")
end
function B.host()
    local net=B.state().network
    if net and net.is_server~=nil then return not not net.is_server end
    local _,keep=B.level()
    return keep
end
function B.say(key,...)
    if mod:is_enabled() then mod:echo("%s",mod:localize(key,...)) end
end
function B.threshold()
    local n=B.setting("override_target_threshold",0)
    return n>=5 and n<=16 and math.floor(n) or B.server_threshold
end

-- Delay binding until the class actually exists. Each VMF origin is registered once.
function B.bind(class,method,fn,origin)
    B.hooks[#B.hooks+1]={class,method,fn,origin}
end
local function bind(h)
    local obj,method,fn=rawget(_G,h[1]),h[2],h[3]
    if type(obj)~="table" or type(obj[method])~="function" then return false end
    if h[4] then
        local original=obj[method]
        mod:hook_origin(obj,method,function(...)
            if not B.active() then return original(...) end
            return fn(original,...)
        end)
    else
        mod:hook(obj,method,function(orig,...)
            if not B.active() then return orig(...) end
            return fn(orig,...)
        end)
    end
    return true
end
local function install()
    local old=get_mod("twitch_modded_unlock")
    local conflict=old and B.call(old,"is_enabled")
    if conflict and not B.conflict then B.say("conflict") end
    B.conflict=conflict
    if not B.active() then return end
    B.complete=true
    for _,h in ipairs(B.hooks) do
        if not B.installed[h] then B.installed[h]=bind(h) end
        if not B.installed[h] then B.complete=false end
    end
    B.next_bind=B.now+1
end
B.install=install

function B.reset(new_visit)
    B.generation=(B.generation or 0)+1
    B.decisions_by_vote_key,B.spoken,B.finished={},{},{}
    B.result_targets={}
    B.last_key,B.last_vote,B.last_decision,B.last_sent=nil,nil,nil,nil
    B.last_http,B.latency,B.player_count="-",0,0
    B.next_probe,B.probe=nil,nil
    if new_visit==nil then B.hosts_until=nil end
    if new_visit then B.attempts,B.next_auto,B.manual_stop=0,B.now+3,false end
    local t=B.managers().twitch
    if t then t._should_retry=false end
end
B.reset(true)
for _,name in ipairs({"unlock","telemetry","targeted"}) do
    mod:dofile("scripts/mods/mutitwitch/mutitwitch_"..name)
end

local function command(key,fn)
    mod:command(key,mod:localize(key),function(...)
        if not B.active() then return end
        if not B.host() then return B.say("host_only") end
        if not pcall(fn,...) then B.say("failed") end
    end)
end

local function status()
    local url,mode,port=B.route()
    local d=B.last_decision
    B.say("status",mode,url or "-",tostring(port),tostring(B.last_http),B.latency,
        tostring(B.player_count),B.map_name or "-",B.threshold(),d and (d.choice.." "..(d.reason or "")) or "-")
end
command("director_status",status)
command("director_ping",B.ping)
command("director_broadcast",function(value)
    if value=="on" or value=="off" then mod:set("broadcast_chat",value=="on")
    elseif value then return B.say("invalid",mod:localize("director_broadcast")) end
    B.say("broadcast",B.setting("broadcast_chat",true) and "on" or "off",B.server_broadcast and "on" or "off")
end)
command("director_say",function(...)
    local msg=table.concat({...}," ")
    if msg=="" then msg="系统公屏播报测试成功！" end
    B.send_system_broadcast(msg)
end)
command("director_host",function(ip,http,irc)
    if not ip or ip=="" then
        mod:echo("IP=%s HTTP=%s IRC=%s",B.setting("director_host",""),tostring(B.setting("director_mod_port",8767)),
            tostring(B.setting("director_irc_port",6667)))
        return status()
    end
    local function port(v)
        local n=tonumber(v)
        return n and n==math.floor(n) and n>=1 and n<=65535
    end
    if ip=="clear" or ip=="hosts" then
        mod:set("director_host","")
        mod:set("connection_mode","hosts")
    elseif B.private(ip) and (not http or port(http)) and (not irc or port(irc)) then
        mod:set("director_host",ip)
        if http then mod:set("director_mod_port",tonumber(http)) end
        if irc then mod:set("director_irc_port",tonumber(irc)) end
        mod:set("connection_mode","auto")
    else return B.say("invalid",mod:localize("director_host")) end
    B.reset()
    B.say("saved")
end)
command("twitch_connect",function(name)
    if name and name~="" then
        if not name:match("^[%w_]+$") then return B.say("invalid",mod:localize("twitch_connect")) end
        mod:set("channel_name",name)
    end
    B.manual_stop=false
    B.connect(false)
end)
command("twitch_disconnect",function()
    B.manual_stop=true
    B.connect_request=nil
    local t=B.managers().twitch
    if t then t._should_retry=false; t:disconnect() end
    B.say("stopped")
end)
command("twitch_status",function()
    local m=B.managers()
    local t=m.twitch or {}
    local token=B.call(m.backend,"get_twitch_app_access_token")
    mod:echo("connected=%s connecting=%s user_name=%s offline_mode=%s token_ok=%s",
        tostring(t._connected or false),tostring(t._connecting or false),t._twitch_user_name or "-",
        tostring(B.call(m.account,"offline_mode")),tostring(type(token)=="string" and token~=""))
end)

local function tick()
    if not B.in_game or B.now<(B.ready_at or 0) then return end
    local net=B.state().network
    if net and type(net.game)=="function" and not B.call(net,"game") then return end
    local level,keep=B.level()
    if not level or not B.host() then
        if B.level_key then B.level_key=nil; B.reset(true) end
        return
    end
    if B.level_key~=level or B.keep~=keep then
        B.reset(B.level_key~=nil)
        B.next_auto=B.now+3
        B.level_key,B.keep=level,keep
    end
    if keep then B.auto_connect() end
    B.poll()
end
mod.update=function(dt)
    B.now=B.now+math.max(dt or 0,0)
    if not B.complete and B.now>=(B.next_bind or 0) then
        B.next_bind=B.now+1
        install()
    end
    if not B.active() then return end
    if not pcall(tick) and B.now>=(B.next_warning or 0) then
        B.next_warning=B.now+30
        B.say("report_error")
    end
end
mod.on_setting_changed=function(key)
    if key=="override_target_threshold" then
        local n=B.setting(key,0)
        if n~=0 and (n<5 or n>16) then mod:set(key,0) end
    elseif key=="connection_mode" or key=="director_mod_port" or key=="director_irc_port" then
        B.reset()
    end
end
mod.on_game_state_changed=function(state,name)
    if name=="StateIngame" and state=="enter" then
        B.in_game=true
        B.ready_at=B.now+2
    elseif (name=="StateIngame" and state=="exit") or name=="StateLoading" then
        B.in_game=false
        B.level_key=nil
        B.flight=nil
        B.reset(true)
    end
    install()
end
mod.on_all_mods_loaded=install
mod.on_enabled=install
mod.on_disabled=function()
    B.restore_vote_widgets()
    B.reset()
end
B.in_game=B.state().game_mode~=nil
install()
