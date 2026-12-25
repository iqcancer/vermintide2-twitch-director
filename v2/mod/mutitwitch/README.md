# MutiTwitch 导演桥

仅在 Windows《末世鼠疫 2》Modded Realm 使用。只需房主安装 [Vermintide Mod Framework（VMF）](https://steamcommunity.com/sharedfiles/filedetails/?id=1369573612) 和本 Mod。请先确认导演机运行的版本已经支持阶段 1 接口 `/api/v2/mod/ping`、`/api/v2/mod/state`。旧版仅支持 OCR 的 EXE 需要另行升级。

## 构建与加载

1. 用 Steam 库的「工具」安装免费 [Warhammer: Vermintide 2 SDK (Alpha)](https://steamdb.info/app/866060/)。解压 [Vermintide Mod Builder](https://github.com/Vermintide-Mod-Framework/Vermintide-Mod-Builder/releases)，在其目录运行 `.\vmb.exe config`，确认游戏编号为 `2`。把整个源码目录放到 `mods\mutitwitch\`，确保里面直接是 `mutitwitch.mod`。
2. 只编译可用 `.\vmb.exe build mutitwitch --no-workshop`，检查 `bundleV2` 下的 `.mod` 和 `.mod_bundle`。也可在源码目录运行 `.\build_with_sdk.ps1`，可选 `-SdkRoot 'D:\SteamLibrary\steamapps\common\Vermintide 2 Modding Tools'`。该脚本拒绝覆盖已有 `bundleV2`，不上传。仅编译不会自动新增启动器条目。
3. **首次私有发布**会上传至 Steam。确认 `itemV2.cfg` 的 `visibility` 为 `private` 且未填 ID，在 VMB 目录执行 [`.\vmb.exe publish mutitwitch`](https://github.com/Vermintide-Mod-Framework/Vermintide-Mod-Builder/wiki/Command-:-Publish)，在新条目页面订阅，等下载完成。保存 VMB 回写的 `published_id`，勿借用旧 Mod 的 ID。
4. **以后更新**先退出游戏。保留带 ID 的配置，再运行 [`.\vmb.exe build mutitwitch`](https://github.com/Vermintide-Mod-Framework/Vermintide-Mod-Builder/wiki/Command-:-Build) 原地更新本机工坊缓存。此操作不会更新云端版本。
5. 启动器选择 Modded Realm，**VMF 第 1，mutitwitch 第 2**。停用旧的 `twitch_modded_unlock`，避免重复接管 Twitch。若已同时加载，请关闭游戏后重新排序。

## 连接导演机

- **局域网直连**。进城堡输入 `/director_host 192.168.1.23 8767 6667`，换成导演机实际 IPv4 和端口。同机可用 `127.0.0.1`，需与服务端监听地址相符。不需要 DirectorClient、hosts 或证书。HTTP 和 IRC 均为明文，仅在可信私网或回环使用。
- **Hosts 模式**。先在游戏机运行并连接 DirectorClient，再进游戏。默认未填 IP 时使用 `https://api.twitch.tv` 和 `irc.chat.twitch.tv:6667`。Mod 先检查导演机 ping 响应才会上报。游戏期间保持客户端运行。
- VMF 默认 `auto`，有直连 IP 时优先直连，也可强制 `hosts` 或 `direct`。更换地址或重启导演机后用 `/twitch_disconnect`、`/director_ping`、`/twitch_connect rat` 依次重连。`/twitch_status` 应显示 `connected=true`，导演台应显示 Mod 直读。首次进城堡约 3 秒后自动连接，失败间隔 10 秒，本次最多自动尝试 3 次。可在 VMF 关闭自动连接。
- 房主会向导演机发送队员名字、玩家 ID、血量与装备、地图战况和投票。请告知队友。只断开 Twitch 不会停止上报，停止上报请在 VMF 禁用本 Mod。
- 使用原生 Twitch 页签开启游戏。战斗中每秒上报，城堡每 3 秒上报，新投票最快 0.3 秒触发，混沌荒原同步上报可选路线节点（诅咒/词缀/赐福/祭坛）与队内金币。5 种指定 Buff 与 7 种道具按玩家 ID 精准发放，道具支持原生赠送音效与侧栏弹窗，满格或携带书籍时安全掉落于目标上方（`z + 1.5`）不穿地。默认 6 人以下（含 6 人）选 1 人，7 人起选 2 人。VMF 门槛 `0` 跟随服务端，`5–16` 本地覆盖。四选一面板按英雄去重并支持 1–5 英雄与双中奖横幅。掉线或倒地时优先从胜出英雄补选，再从其余存活队员补选。公屏播报使用非玩家系统接口，需 VMF 和服务端均允许。

## 聊天命令

| 命令 | 用法 |
| --- | --- |
| `/director_host [IP] [HTTP端口] [IRC端口]` | 无参数查看，填写私网或回环 IPv4 后持久保存。`clear` 或 `hosts` 清除 IP 并切回 Hosts |
| `/director_ping` | 立即测试导演接口并显示耗时 |
| `/director_status` | 查看连接模式、地址、上报状态与延迟、人数、地图、门槛和最近决策 |
| `/director_broadcast [on\|off]` | 查看或设置本地播报开关 |
| `/twitch_connect [频道]` | 手动连接，默认 `rat`，记住上次填写的频道 |
| `/twitch_disconnect` | 断开并暂停本次城堡自动连接，手动连接可恢复 |
| `/twitch_status` | 显示连接中、已连接、用户名、离线后端及 Token 可用状态 |

## 开发验证

在 `v2` 下用含服务端依赖和 `lupa==2.9`（仅测试用）的 Python 运行 `python -B tests/test_mod_mutitwitch.py`。测试用 Lua 5.1 模拟 VMF、游戏对象和 RPC，通过真实回环 HTTP、HTTPS、IRC 连接临时 Host。游戏运行不需要 Python。测试不覆盖 SDK 实际编译、Steam 发布和真实队友的网络同步。
