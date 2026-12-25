local mod = get_mod("mutitwitch")
local function number(id, default, low, high)
    return { setting_id=id, type="numeric", default_value=default, range={low,high}, decimals_number=0 }
end

return {
    name=mod:localize("mod_name"), description=mod:localize("mod_description"), is_togglable=true,
    options = { widgets = {
        { setting_id="connection_mode", type="dropdown", default_value="auto", options={
            { text="mode_auto", value="auto" },
            { text="mode_hosts", value="hosts" },
            { text="mode_direct", value="direct" },
        }},
        number("director_mod_port",8767,1,65535),
        number("director_irc_port",6667,1,65535),
        { setting_id="auto_connect_in_keep", type="checkbox", default_value=true },
        { setting_id="broadcast_chat", type="checkbox", default_value=true },
        number("override_target_threshold",0,0,16),
    }},
}
