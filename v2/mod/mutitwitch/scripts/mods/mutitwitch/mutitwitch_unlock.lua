local mod=get_mod("mutitwitch")
local B=mod.bridge
local call=B.call
local token="local_director_token"
local helix="https://api.twitch.tv/helix/"

function B.private(ip)
    if type(ip)~="string" then return false end
    local a,b,c,d=ip:match("^(%d+)%.(%d+)%.(%d+)%.(%d+)$")
    if not a then return false end
    for _,part in ipairs({a,b,c,d}) do
        if #part>3 or tonumber(part)>255 or tostring(tonumber(part))~=part then return false end
    end
    a,b=tonumber(a),tonumber(b)
    return a==10 or a==127 or a==172 and b>=16 and b<=31 or a==192 and b==168
end

function B.route()
    local mode,ip=B.setting("connection_mode","auto"),B.setting("director_host","")
    if mode=="direct" or mode=="auto" and ip~="" then
        local port=B.setting("director_irc_port",6667)
        if not B.private(ip) then return nil,"direct",port end
        return "http://"..ip..":"..B.setting("director_mod_port",8767),"direct",port,ip
    end
    return "https://api.twitch.tv","hosts",6667
end

function B.ssl(curl,mode)
    local api=curl and curl._curl
    if mode=="hosts" and rawget(_G,"IS_WINDOWS") and api and api.OPT_SSL_OPTIONS and api.SSLOPT_NO_REVOKE then
        return {[api.OPT_SSL_OPTIONS]=api.SSLOPT_NO_REVOKE}
    end
    return {}
end

local function twitch(name)
    return type(name)=="string" and name:lower():find("twitch",1,true)
end
local function layout(orig,self,name,...)
    if twitch(name) then return false end
    return orig(self,name,...)
end
B.bind("UIManager","is_ui_layout_hidden",layout)
B.bind("UIManager","is_ui_layout_disabled",layout)
B.bind("StartGameStateSettingsOverview","can_use_streaming",function() return true end)
B.bind("StartGameStateSettingsOverview","on_enter",function(orig,self,...)
    if B.install then B.install() end
    return orig(self,...)
end)
local function unlock_panel_buttons(self)
    if call(self,"_is_in_quickplay_weave_menu") then return end
    for _,w in ipairs(self._title_button_widgets or {}) do
        local c=w.content
        if twitch(c and c.layout_name) or twitch(w.layout_name) or w.disable_function_name=="_streaming_disable_function" then
            w.is_layout_disabled=false
            if c then
                c.disabled=false
                if c.button_hotspot then c.button_hotspot.disable_button=false end
            end
        end
    end
end
local function unlock_game_mode_buttons(self)
    for _,w in ipairs(self._game_mode_widgets or {}) do
        local c=w.content
        if twitch(c and c.layout_name) then
            c.disabled=false
            if c.button_hotspot then c.button_hotspot.disable_button=false end
        end
    end
end
for _,panel_class in ipairs({"StartGameWindowPanelConsole","StartGameWindowDeusPanel"}) do
    B.bind(panel_class,"_streaming_disable_function",function(_,self)
        return call(self,"_is_in_quickplay_weave_menu") or false
    end)
    B.bind(panel_class,"_update_title_buttons_disable_status",function(orig,self,...)
        local result=orig(self,...)
        unlock_panel_buttons(self)
        return result
    end)
    B.bind(panel_class,"on_enter",function(orig,self,...)
        local result=orig(self,...)
        unlock_panel_buttons(self)
        return result
    end)
end
B.bind("StartGameWindowGameMode","create_ui_elements",function(orig,self,...)
    local result=orig(self,...)
    unlock_game_mode_buttons(self)
    return result
end)
B.bind("StartGameWindowGameMode","update",function(orig,self,...)
    unlock_game_mode_buttons(self)
    return orig(self,...)
end)

local function string_or(value,default)
    return type(value)=="string" and value~="" and value or default
end
local function access(orig,...)
    return string_or(orig(...),token)
end
B.bind("BackendManagerPlayFab","get_twitch_app_access_token",access)
B.bind("PlayFabMirrorBase","get_twitch_app_access_token",access)
B.bind("TwitchManager","update",function(orig,self,dt,t)
    if self._should_retry and type(t)=="number" and type(self._next_retry_time)=="number" and t>=self._next_retry_time then
        local live=call(B.managers().backend,"get_interface","live_events")
        if type(live)~="table" or type(live.request_twitch_app_access_token)~="function" then
            self._should_retry=false
            local base,mode=B.route()
            local ok_retry=B.host() and not B.manual_stop and base and (mode~="hosts" or B.now<(B.hosts_until or 0))
            if ok_retry then
                self:cb_request_twitch_access_token(token)
            else
                self._connecting=false
                local fail=self._connection_failure_callback
                self._connection_failure_callback=nil
                B.try(fail,mod:localize("failed"))
            end
        end
    end
    return orig(self,dt,t)
end)
B.bind("TwitchManager","cb_request_twitch_access_token",function(orig,self,value,...)
    if not B.host() then return orig(self,value,...) end
    self._num_retries=self._num_retries or 0
    if self._num_retries>=6 or B.manual_stop then value=nil else value=string_or(value,token) end
    return orig(self,value,...)
end)

B.bind("IRCManager","connect",function(orig,self,user,password,settings,...)
    local base,mode,port,ip=B.route()
    if B.host() and mode=="direct" and settings and settings.address=="irc.chat.twitch.tv" then
        if not base then return B.say("no_host") end
        local copy={}
        for k,v in pairs(settings) do copy[k]=v end
        copy.address,copy.port=ip,port
        settings=copy
    end
    return orig(self,user,password,settings,...)
end)

-- Native cb_on_user_info_received builds the second URL itself. Swap only
-- this manager's GET adapter during that synchronous call, never global curl.
B.bind("TwitchManager","cb_on_user_info_received",function(orig,self,...)
    if not B.host() then return orig(self,...) end
    local base,mode=B.route()
    local rest=self._rest_interface
    local request=B.connect_request
    if not base or not rest then self._connecting=false; return end
    self._rest_interface={get=function(_,url,headers,cb,userdata,options)
        if url:sub(1,#helix)==helix then
            url=base.."/helix/"..url:sub(#helix+1)
            options=B.ssl(rest,mode)
            local streams=cb
            cb=function(...)
                if B.connect_request~=request then return end
                if not B.active() or not B.host() or B.route()~=base then self._connecting=false; return end
                return streams(...)
            end
        end
        return rest:get(url,headers,cb,userdata,options)
    end}
    local ok,value=pcall(orig,self,...)
    self._rest_interface=rest
    if ok then return value end
    self._connecting=false
    B.try(self._connection_failure_callback,mod:localize("failed"))
end)

B.bind("TwitchManager","connect",function(orig,self,name,fail,success,retry)
    if not B.host() then return orig(self,name,fail,success,retry) end
    local m=B.managers()
    local base,mode=B.route()
    local rest=m.curl or self._rest_interface
    local function abort()
        self._connecting=false
        B.try(fail,mod:localize("failed"))
    end
    if not base or not rest or not rest.get then return abort() end
    name=string_or(name,"rat")
    if not name:match("^[%w_]+$") then return abort() end
    -- Never forward real Twitch credentials to a plaintext LAN endpoint.
    local id,bearer="local_director",token
    if mode=="hosts" then
        id=string_or((self._twitch_settings or {}).client_id,id)
        bearer=string_or(call(m.backend,"get_twitch_app_access_token"),token)
    end
    self._headers={"Content-Type: application/json","Client-ID: "..id,"Authorization: Bearer "..bearer}
    self._connection_failure_callback,self._connection_success_callback=fail,success
    self._rest_interface,self._twitch_user_name,self._connecting=rest,name,true
    self._should_retry=false
    self._num_retries=retry and self._num_retries or 0
    local request={}
    B.connect_request=request
    local function users(...)
        if B.connect_request~=request then return end
        if not B.active() or not B.host() or B.route()~=base then self._connecting=false; return end
        self:cb_on_user_info_received(...)
    end
    if not pcall(rest.get,rest,base.."/helix/users?login="..name,self._headers,users,
                 {"User Data",name},B.ssl(rest,mode)) then abort() end
end,true)

function B.connect(quiet)
    local t=B.managers().twitch
    local name=B.setting("channel_name","rat")
    local function tell(k) if not quiet and B.active() then B.say(k,name) end end
    if not B.route() then return tell("no_host") end
    if not t or not t.connect then return tell("failed") end
    if t._connected or t._connecting then return tell("busy") end
    tell("connecting")
    t:connect(name,function() tell("failed") end,function() tell("accepted") end)
end
function B.auto_connect()
    local t=B.managers().twitch
    local base,mode=B.route()
    if not t or not B.setting("auto_connect_in_keep",true) or B.manual_stop or not base
       or (mode=="hosts" and B.now>=(B.hosts_until or 0))
       or t._connected or t._connecting or B.attempts>=3 or B.now<B.next_auto then return end
    B.attempts=B.attempts+1
    B.next_auto=B.now+10
    B.connect(true)
end
