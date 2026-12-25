return {
    run = function()
        fassert(rawget(_G, "new_mod"), "Load Vermintide Mod Framework before MutiTwitch.")
        new_mod("mutitwitch", {
            mod_script = "scripts/mods/mutitwitch/mutitwitch",
            mod_data = "scripts/mods/mutitwitch/mutitwitch_data",
            mod_localization = "scripts/mods/mutitwitch/mutitwitch_localization",
        })
    end,
    packages = { "resource_packages/mutitwitch/mutitwitch" },
}
