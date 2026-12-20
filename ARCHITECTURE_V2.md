# 《战锤：末世鼠疫2》Twitch AI 导演台 V2 架构与迁移方案

2026-12-20 · Windows x64 · 设计稿。现网 V1 继续运行。下文的模块、接口、默认策略和验收指标均为拟议设计，真机事实单独列出。本次仅作只读盘点和文档编写。

## 1. 交付决定

| 交付物 | 用户体验 | 推荐实现 |
|---|---|---|
| `DirectorServer.exe` | 双击即启动服务，显示小型状态窗，自动打开本机管理页。关闭浏览器不影响连接 | Python 3.14 + Tk 状态窗 + 内嵌 Web UI + PyInstaller 单文件无控制台。保留已经跑通的协议、系统 OCR 与策略 |
| `DirectorClient.exe` | 双击进入 GUI，首次配对后自动检查、配置、抓屏。可随时调整五个框，点 × 即还原退出 | C# / .NET 10 LTS WinForms，win-x64 自包含单文件。普通权限主窗 + 同一 exe 按需启动的受限提权实例 |

**分发清单只有上表两项。** 运行时各自在本机创建数据目录，配置、词典、密钥和恢复记录跨升级保留。无需另发 Python、脚本、证书、JSON 或运行库。默认单导演机配一台游戏机，规则模式无外部 API 费用，无 GPU 推理或独立 OCR 模型。可选 LLM 费用另计。

首次使用时，导演机选择专用网卡，显示地址、证书指纹和限时配对入口。游戏机输入地址，核对指纹，授权系统变更。出现“已就绪，等待游戏 JOIN”后，在游戏内连接 Twitch。以后记住配对，已有同一证书时跳过安装。退出客户端无需服务器在线。涉及机器级写入时 Windows 仍可能要求 UAC。

### 1.1 本机盘点与构建取舍

- 只读 `C:\Program Files\dotnet\dotnet.exe --info` 显示 Windows 10.0.26100、win-x64，唯一 SDK **8.0.406**，MSBuild 17.11.22，Host 9.0.6。`Microsoft.WindowsDesktop.App` 和 `Microsoft.NETCore.App` 均为 **6.0.36 / 8.0.13 / 9.0.6**，`Microsoft.AspNetCore.App` 为 6.0.36 / 8.0.13。有 WindowsDesktop 引用包，无额外 workload。Host 9 不代表装了 SDK 9。
- 现有 SDK 可先做 `net8.0-windows` 界面和模拟事务原型。按 [微软支持周期](https://dotnet.microsoft.com/en-us/platform/support/policy/dotnet-core)，8、9 已于 2026-11-10 结束支持。正式构建机要补装受支持的 .NET 10 SDK 与 win-x64 发布包，锁定维护补丁并定期重发自包含版本。游戏机无需安装 SDK。此次未安装任何工具。
- 本机 Python 3.14.7 x64、pythonw、Tk 9.0、cryptography 51.0.0、requests 2.34.2、pywin32 312 可用，未发现 PyInstaller。保留 Python 服务端能沿用现有规则与测试。`.pyw` 适合本机开发，仍需解释器及库。正式构建用隔离环境锁定 [PyInstaller](https://pyinstaller.org/en/stable/) 与依赖，先验证目录包，再验证单文件冷启动、临时解包、杀软和资源路径。
- 客户端优先 WinForms。屏幕像素、GDI、托盘、注册表、证书库和 Windows 消息可在同一技术栈处理。WPF 的矢量控件和动画更强，但五个矩形需额外处理 DIP 与物理像素映射。Python + Tk + PyInstaller 也可免装 Python，代价是 DPI、UAC、原生句柄和恢复逻辑需要更多桥接和打包测试。自包含 .NET 的代价是文件较大、运行库补丁由发布方维护。两种体积与启动耗时以干净机实测为准。

### 1.2 构建约定

以下仅供未来构建机使用。项目属性设 `OutputType=WinExe`、`UseWindowsForms=true`、`TargetFramework=net10.0-windows`、`AssemblyName=DirectorClient`、`ApplicationHighDpiMode=PerMonitorV2`。客户端清单默认 `asInvoker`。图标、默认 JSON、词表和前端编译资源都嵌入应用，符号另存构建档案。

```text
dotnet publish src/DirectorClient/DirectorClient.csproj -c Release -r win-x64 --self-contained true -p:PublishSingleFile=true -p:IncludeNativeLibrariesForSelfExtract=true -p:PublishTrimmed=false -p:DebugType=embedded
python -m PyInstaller --clean --onefile --windowed --name DirectorServer src/server/main.pyw
```

服务端用导入的 Python 资源模块打入 HTML/CSS/JS、词表、OCR 固定程序文本，必要时改用固定 spec 收集 Tk 与原生库。禁止打入现场配置、私钥、现有公共证书和用户数据。无控制台模式以轮转日志、GUI 错误提示替代 stdout，所有内部子进程隐藏控制台。服务端不以管理员运行单文件解包程序。

[.NET 单文件说明](https://learn.microsoft.com/en-us/dotnet/core/deploying/single-file/overview)指出原生库可在启动时解包。持久数据不得放入解包目录。提权实例必须保证可执行文件及原生依赖加载路径不受低权限篡改。将同用户分权、临时目录权限、签名和加载路径列为发布检查。无法保证安全解包时，改为在客户端资源内嵌签名的原生小助手，由助手在提权界面再次确认变更并校验自身完整性，禁止提权加载外部 DLL，仍只分发一个客户端文件。

## 2. 已验证的协议事实与真机坑点（原文保留）

1. **服务端协议**（已对鼠疫2 Lua 源码 `twitch_manager.lua` 和真机验证）：
   - 游戏机连 `https://api.twitch.tv:443` 会依次请求 `/helix/users?login=<name>` 和 `/helix/streams?user_id=<id>`；固定返回 `{"data":[{"id":"420","login":"rat","user_login":"rat"}]}` 即可两步全过；若 TLS 握手后客户端未发任何 HTTP 字节就断开，不要误报 200。
   - 游戏机连 `irc.chat.twitch.tv:6667` 发送 `JOIN #channel` / `PING`，服务端跟随 `#channel`（默认 `#rat`）、回复 `PONG`，推送 `:Rat{n}!rat{n}@user.tmi.twitch.tv PRIVMSG {channel} :#A\r\n`（`#A`~`#E`）。
   - 游戏内 `T` 键聊天框受 `-use-global-chat` 控制默认关闭，Twitch IRC 无法反向向公屏打字，不要设计该功能。
   - **证书坑**：必须使用**单张自签名根证书**（含 `SAN: DNS:api.twitch.tv`, `BasicConstraints(ca=True, path_length=0)`, `serverAuth`）直接导入客户端 `Cert:\LocalMachine\Root`；绝不能用两级 CA->叶证书链，否则 Windows Schannel 会报 `CERT_TRUST_REVOCATION_STATUS_UNKNOWN` 拒绝连接。服务端私钥只留服务端，客户端只拿公共 `.crt`（可考虑服务端暴露 `/api/ca.crt` 供客户端首次拉取并按指纹校验，实现真正只需分发一个服务端文件 + 一个客户端 exe）。
   - 服务端重启会断开已有 IRC TCP 连接，界面需明显提示重连。
2. **客户端代理绕过坑**：游戏机可能开着指向 `127.0.0.1:7890` 的系统代理（Clash/Mihomo）。修改 `HKCU\...\Internet Settings` 的 `ProxyOverride` 追加 `api.twitch.tv;irc.chat.twitch.tv` 时，`<local>` 必须保留在末尾；同时提醒 TUN 模式需在代理软件侧排除这两个域名。修改前应保存快照以便退出时精确还原。
3. **OCR 与 HUD 实测坑**：
   - 使用系统内置 `Windows.Media.Ocr`（`zh-Hans-CN`，零显存零依赖），但会在每个汉字之间插空格，需折叠。
   - 鼠疫2 Twitch 投票框在**正下方横排左右分栏**（`#A` 在左 `#B` 在右，文字在各自下方），需按水平中心 `cx` 最近列归属文本。
   - 紫色 Twitch 图标只有 ~16×16px，稀疏网格会跳过，必须对投票条正中 (`x=0.44..0.56, y=0.25..0.65`) 做密集采样。
   - 实测真机默认 16:9 比例坐标（无边框窗口化）：
     - `vote_region`: `x=0.30, y=0.65, w=0.40, h=0.20`
     - `hp_bars`: P1(`0.0395, 0.1591, 0.0565, 0.0124`), P2(`0.0395, 0.3627, 0.0565, 0.0124`), P3(`0.0395, 0.5662, 0.0565, 0.0124`), P4自身(`0.3815, 0.9751, 0.2385, 0.0160`，避开上方紫色大招条)。
   - 实测战斗血条满血约为 79%~98%（白字数字描边占暗像素），倒地/无数据时呈红或暗。
   - OCR 抖动与粘连去重：同时用 `SequenceMatcher >= 0.72` 与去标点字符集合 Jaccard `>= 0.70`（时间窗口 `max(cooldown*3, 40s)`）。
   - 肥鲨中文事件使用俏皮标题（如 `恐怖触手`/`横冲直撞`/`子弹横飞`/`屏住呼吸`），已有初步词表在 `director.py`。
   - 需保留可选的纯文本 OpenAI-compatible LLM 接口槽位（默认关闭，0 图片 token）。

## 3. 现有实现与改造边界

| 已读文件 | 可继承行为 | V2 要解决的问题 |
|---|---|---|
| `server.py` | 两个 socket 服务、按连接保存频道、最近 30 条记录、面板、手动投票、帧与心跳 | 当前非空 HTTP 就给 200，管理和收图共用未鉴权监听，启动写 `client_kit/ca.crt`。配置只改内存，锁内等待 LLM 和发包，模拟和零送达会推进真实状态，历史使用 `innerHTML` |
| `config.json` | 当前公布地址 `192.168.50.207`，端口 443/6667/8765，重复 1 次，调皮、自动开启、冷却 12 秒、最少 2 项、LLM 关闭 | `0.0.0.0` 不作新默认。`decide_delay_sec=0.4` 在 V1 未使用，迁移时保持无额外延时并提示 |
| `certs.py`、`client_kit/ca.crt` | 现有公共 PEM，生成器的 `ca.crt` 与 `server.pem` 同证，SAN 另含 `127.0.0.1` | 只判断文件齐全，缺件会重建，直接运行可强制换证，私钥未加密。需校验证书与密钥配对，禁止静默换证 |
| `director.py` | 中英文词表、横排及行内解析、四性格、连坑连救、纯文本回退 | 词表硬编码，`decide` 内部改变连击。拆为纯解析、评分、提案、发送后提交 |
| `ocr_worker.py` | 常驻 PowerShell 调 WinRT，行坐标 `x/cx/y`，临时图 finally 清理，空响应重试 | 增加无黑框、启动与识别期限、stderr 排空、失败隔离和残图清理 |
| `client_kit/client_agent.ps1`、`client_config.json` | 五区、颜色判断、亮度变化检测、心跳 | 只用主屏，静态预览需改 JSON，上传同步阻塞。移入 C# 抓图与校准模块 |
| `client_kit/setup_client.ps1`、`cleanup_client.ps1` | 处理 Root、hosts、代理和 DNS | 按 Subject 模糊删证书、过滤整行、重写文件，未恢复代理。旧脚本没有足够信息恢复此前已被覆盖的值 |
| `README.md`、`setup_server_firewall.ps1` | 现行操作顺序和 Private 入站端口 | 去掉脚本交付，缩小来源范围，避免按显示名删除已有规则 |
| `tests/test_director.py` | 中英文、中性目标、固定随机种子、临时端口 TLS + IRC + 纵排合成 PNG + 手动投票 + 页面 | 需补真实横排、Schannel、断电恢复、权限、热更和打包测试。Python TLS 测试无法代替 Windows 真机验证 |

## 4. 总体架构

```mermaid
flowchart LR
  subgraph G["游戏机"]
    Game["鼠疫2 · 无边框"]
    UI["普通权限 GUI / TopMost 校准"]
    Cap["五区采集 / 像素统计"]
    Tx["会话协调器 / HKCU 快照"]
    Admin["提权助手 / 机器事务日志"]
    UI --> Cap
    UI --> Tx
    Tx <-->|本机受限管道| Admin
    Admin --> Sys["Root / hosts / DNS"]
  end
  subgraph S["导演机"]
    Web["本机浏览器"] -->|回环管理 API| App["应用服务 / 配置与词典"]
    App -->|不可变快照| D["串行决策与去重"]
    API["443 · Helix TLS"]
    IRC["6667 · IRC 连接表"]
    In["8765 · 配对 / 收图 HTTPS"] --> Q["最新帧"] --> OCR["Windows OCR"] --> D
    D --> IRC
    IRC -->|状态| App
    Keys["本机证书与密钥"] --> API
    Keys --> In
  end
  Game -->|两步 GET| API
  Game <-->|JOIN / PING / 票| IRC
  Tx <-->|配对 / 状态| In
  Cap -->|投票区 PNG + 四条数值| In
  D -.可选纯文本.-> LLM["OpenAI 兼容服务"]
```

游戏只连接原协议。客户端直接拨号选定的导演机 IP。管理页绑定 `127.0.0.1` 独立端口，建议 8766。8765 改为专用 HTTPS 数据入口。游戏 443 不提供管理、取证或上传接口。V1 的 HTTP 客户端不能直接接入 V2。所有端口均为 TCP。

## 5. 服务端实现

### 5.1 模块与生命周期

| 模块 | 职责与不变量 |
|---|---|
| `AppHost / Shell` | 单实例，双击第二次唤回面板。Tk 主线程只处理界面，后台启动监听。显示实际地址、配对、OCR、IRC、错误和“打开管理页”。关闭状态窗给出隐藏或退出选择，退出前明确中断风险 |
| `StateStore / CertificateStore` | `%LOCALAPPDATA%\VermintwitchDirector\Server\` 存放版本化 `state.json`、上次良好备份、配对与证书材料、轮转日志。私钥及 LLM 密钥单独保护。运行时数据不写程序目录 |
| `GameApi / IrcHub` | 路由严格限于第 2 节，限头部 16 KiB、超时 3 秒，完整请求成功写出才记 200。空读、超时、截断分列。IRC 按 CRLF 分帧、限制行长，独立处理 PING，每连接串行写，慢连接不占全局锁 |
| `AdminHttp / IngestHttps` | 本机管理与局域网收图使用不同路由表、凭据和监听器。原型 `ThreadingHTTPServer` 可作为测试适配器，发布版选带并发上限、超时和 TLS 的维护中 HTTP 服务实现，例如 aiohttp。阻塞任务移出事件循环 |
| `OcrSupervisor / Parser` | 预热一个常驻系统 OCR worker，单请求串行，传回原文和坐标。按第 2 节解析并输出未打分的选项 |
| `Dictionary / Policy / TextModel` | 按版本编译只读关键词索引，保留 V1 规则函数和可注入随机源。提案返回选择、理由、命中词、来源，不改战局 |
| `DecisionCoordinator / History` | 单写者管理会话、手动覆盖、冷却、签名、连击和 30 条记录。每次记录附 `frame_id / revision / irc_session / delivered` |

```text
启动 → 加载与校验 → 打开本机管理页 → 启动两个游戏监听和收图 → 等待 JOIN → 在线
                      ↘ 配置/端口错误 → 仅管理或部分服务 → 修正后只重试失败模块
在线 → IRC 断开 → 等待重新 JOIN                 在线 ⇄ 自动暂停（手动仍可用）
OCR 异常 → 手动模式 + 后台有限重试 → 自检通过后按原开关恢复
明确退出 → 停收帧 → 废弃未完成提案 → 关闭本实例监听和 worker → 退出
```

- 面板分开指示 TLS 握手、两步 Helix、TCP 已接入、JOIN 频道、最后心跳、OCR 语言和自动状态。重启生成新 `boot_id`。两端见新 ID 或既有 IRC 失联，常驻橙色条“游戏 Twitch 已断开，请在游戏内重新连接”，收到新 JOIN 才清除。收图恢复不能证明游戏已重连。默认频道仍为 `#rat`。
- 参数页分列“运行中”和“待应用”。自动、性格、冷却、最少选项、重复票数、词典、LLM、显示地址立即更新。`advertised_ip` 只影响配对提示。监听 IP、端口、证书先保存为 pending，展示影响范围和当前连接数，用户明确应用后仅重建受影响监听。8765 重绑只让上报重连，管理端口变更自动打开新页面。涉及 6667 或整机退出时明确提示断线。能并行绑定时先验证新监听，失败保留旧监听。地址重叠需要先关旧监听时仅在维护窗口切换，失败回绑并提示重连。
- 游戏固定访问 443/6667，hosts 无法改端口。高级端口只用于隔离测试或已配置端口映射的部署。端口冲突显示地址和错误，不抢占、不关闭占用者。新部署默认选专用 LAN IP，防火墙界面仅建议或经单独授权创建 Private、指定本地地址及游戏机来源 IP 的规则，按自有唯一 ID 维护。V1 的宽规则须单独提示。

### 5.2 每轮决策与容错

1. `POST frame` 校验会话、单调序号与大小后立刻返回接收结果。每台只保留 1 个处理帧和 1 个最新候选，忙时覆盖旧候选。心跳只更新血条与在线时间，不挤掉图片。以服务端单调时钟记录到达时间，建议帧有效期 8 秒。断连或暂停废弃过期任务。
2. 保留 `ocr_worker.py` 的常驻模式，系统 PowerShell 固定内嵌代码走 `CREATE_NO_WINDOW` 和 UTF-8 管道，不拼接外部输入，不放宽系统执行策略。优先内存流，过渡期临时 PNG 放本用户专属目录，finally 删除，启动只清理自有遗留文件。后台读管道，建议预热 10 秒、单帧 3 秒，超时仅重建自有 worker，连续失败退避，禁止重启 IRC。
3. 优先 `zh-Hans-CN → zh-Hans → en-US → 用户语言`，显式标出降级。中文自检失败时暂停中文自动模式，保留手动与诊断。[微软对 Windows.Media.Ocr 的说明](https://learn.microsoft.com/en-us/uwp/api/windows.media.ocr?view=winrt-26100)仅承诺支持有包身份的桌面应用。现机调用成功是实测结果，便携 exe 在不同系统版本仍须以合成中文图和真实裁片验收。无法通过时不宣称支持该系统，也不自动改用云 OCR。
4. 沿用独立标签锚点、纵向差 ≤36 px、横跨 ≥80 px、忽略标签上方超过 25 px 的噪声及纯倒计时。文字按最近 `cx` 分列并按 y 排序，必要时保留词级框拆分跨列粘行。无足够锚点时回退行内多标签和纵排。先折叠汉字间空格，保留英文词距。原始阈值用现有图片基准验证后再按尺寸扩展。
5. 按标签排序构造 `#A:文本|#B:文本`。先检查自动状态、可用游戏会话、有效选项数。窗口内精确相等、SequenceMatcher ≥0.72、去标签分隔和标点空白后的字符集合 Jaccard ≥0.70，**任一命中**即拒绝重复，两者都计算并留诊断值，空集合相似度记 0。窗口取 `max(cooldown*3,40s)`，另设全局冷却。词典版本、血量与评分不进入签名。
6. 评分后按 `mischievous / merciful / cruel / chaos` 选择，保留原有概率、全中性随机、35% 危险和 70% 健康分界。LLM 默认关，开启时只传选项文字、HP 摘要、性格与连击，发往显式配置的 OpenAI 兼容 `/chat/completions`。仅接受当轮有效标签，限长 JSON，5 秒或剩余有效期内超时即按规则回退。外部调用禁止上传截图及无关本机信息，禁止执行回复内容。外网强制 HTTPS，密钥只交指定目标，禁跨站跳转。
7. OCR、网络和 LLM 在锁外运行。提案携带 `revision / session / manual_epoch / frame_id`。发送前串行复核自动开关、当前轮、冷却和版本，变更则丢弃旧提案或按新快照重算。手动票优先、递增 epoch，绑定当前轮后抑制同轮自动补票。无可靠签名时至少进入冷却。模拟使用隔离 RNG 和状态副本，永不发送或改变实战。
8. 仅向当前绑定的游戏会话发 `#A` 至 `#E`，Rat 编号按 V1 循环 0–50，默认重复 1 次。至少一条完整写出后提交该轮签名和时间，自动票再更新连击。零连接不消耗轮次，部分写入或结果不确定时不自动重发并提示人工核对。TCP 写出数不等同于游戏采纳数。

## 6. 内置词典、热更新和 REST 契约

### 6.1 数据模型

内嵌只读出厂词表，首次从 `_GOOD_KEYWORDS`、`_BAD_KEYWORDS` 全量转换，词条使用稳定 ID。运行时只读取一个已解析的有效词典。以下为 `state.json` 结构节选，示例自定义词不预置。

```json
{
  "schema_version": 2,
  "revision": 17,
  "server": {
    "bind_ip": "192.168.50.207", "advertised_ip": "192.168.50.207",
    "api_port": 443, "irc_port": 6667, "ingest_port": 8765, "admin_port": 8766,
    "vote_repeat": 1
  },
  "director": {
    "enabled": true, "personality": "mischievous", "vote_cooldown_sec": 12,
    "min_options": 2,
    "llm": {"enabled": false, "base_url": "", "model": "", "timeout_sec": 5, "secret_ref": null}
  },
  "dictionary": {
    "seed_version": 1,
    "overrides": [
      {"id":"builtin.zh.tentacles","name":"恐怖触手","weight":4,"polarity":"bad","enabled":true,"note":"怪物事件"}
    ],
    "custom": [
      {"id":"6eb71531-fb2a-4984-b5f9-bb3877c45c63","name":"救援物资","weight":3,"polarity":"good","enabled":true,"note":"示例"}
    ],
    "hidden_builtin_ids": []
  }
}
```

- `id` 服务端生成且不可改，`source` 取 `builtin` 或 `custom`，由所在集合推导。名称去首尾空格后 1–64 字符，禁控制字符和正则表达式执行。`weight` 为 1–10 正整数，`polarity=good|bad` 决定正负，`enabled` 必须布尔，备注最多 256 字符、不参与匹配。规范化名称在有效表内唯一，内置重名提示用户编辑原条目。
- 先按 ID 合并内置覆盖，排除隐藏和禁用，再加入启用的自定义项。内置删除写隐藏标记，自定义删除移除该 ID。升级新增词与用户定义重名则保留用户定义并列出冲突。词典页支持搜索、筛选、添加、编辑、开关、删除确认、单项恢复出厂、预览命中及总分，保存后显示新版本。
- 保留 V1 子串包含和累加行为。含汉字的词去空白，英文小写并规范空格。每条每选项只计一次，不同词可叠加。例如“医疗包”同时命中“医疗”和“医疗包”。UI 标出重叠，默认不改为最长匹配。总分 ≥2 为 good、≤−1 为 bad，其余 neutral。权重 1 的单条正向命中仍属中性，预览须展示。
- 所有配置写入共用一个串行写入器。核对 `If-Match` → 校验整份候选 → 预编译新索引 → 同目录临时文件写入并刷盘 → 保留上一有效版本、原子替换 → 短锁交换不可变快照 → 通知 UI。磁盘失败沿用原版本并报错。崩溃后按完整文件恢复，损坏回退备份并提示，未知新版拒绝覆盖。不得重建 IRC、清空冷却或丢失连击。

### 6.2 本机管理 API

基址 `http://127.0.0.1:8766/api/v2`。状态窗打开浏览器时用一次性短期随机值经 URL fragment 换会话，立即清除 fragment。只接受精确 Host、本机 Origin，禁 CORS，使用 HttpOnly、SameSite=Strict 会话与 CSRF 请求头，写入仅允许 JSON。前端使用 `textContent`、严格 CSP、无外部脚本。浏览器失联时显示离线时间。1.5 秒状态轮询不覆盖正在编辑的表单。

| 方法与相对路径 | 请求及结果 |
|---|---|
| `GET /status` | 返回 boot_id、各监听状态、JOIN、OCR、HP、帧龄、当前版本、待应用差异、历史和重连指示 |
| `GET /config`、`PATCH /config` | 返回脱敏运行值与期望值。局部更新，返回 `revision, hot_applied, pending, disconnects`。验证端口 1–65535 与冲突、冷却 2–300 秒、选项 2–5、重复 1–5、性格枚举与超时范围 |
| `PUT /llm/key`、`DELETE /llm/key` | 只写或清除本用户保护的密钥，读取仅返回 `has_key`。变更目标须重新授权密钥 |
| `POST /listeners/apply` | 带预览版本、变更模块和 `ack_disconnect`，仅应用确认的差异。失败返回仍有效地址 |
| `GET /keywords`、`GET /keywords/{id}` | 查询 `q, source, enabled`，返回有效词条、来源、覆盖状态和 ETag |
| `POST /keywords` | 提交 name、weight、polarity、enabled、note，返回 201、新 ID 与版本 |
| `PATCH /keywords/{id}`、`DELETE /keywords/{id}` | 支持单独启停、部分修改或删除，返回新版本与生效状态 |
| `POST /keywords/{id}/reset`、`POST /keywords/preview` | 恢复单个内置项，或用待保存草稿和样例文本试算，不写盘 |
| `POST /simulate`、`POST /vote` | 前者只读沙盒，拒绝 `send=true`。后者传 `{"vote":"#B"}` 与幂等键，返回连接与写出数，无游戏连接返回 409 |
| `POST /pairings`、`DELETE /pairings/{id}` | 开启限时配对或撤销设备，撤销使令牌与待处理帧立即失效 |

写配置、词典和应用监听携带全局 `If-Match: "17"`。例如 `PATCH /keywords/6eb71531-fb2a-4984-b5f9-bb3877c45c63` 请求 `{"enabled":false}`，成功返回 `{"revision":18,"hot_applied":true}` 及 `ETag: "18"`。缺版本 428，版本过期 412，重名 409，字段错误 422，未登录或越权 401/403，持久化失败 500。错误统一 `{"code":"duplicate_name","field":"name","message":"名称已存在"}`，不泄露路径、凭据或堆栈。

### 6.3 局域网数据 API

仅在选定 LAN 地址的 8765 上提供以下 HTTPS 路由。凭据与管理会话完全分离，首版只接纳一台活动设备。同一 IP 只能作为辅助筛选，不能代替认证。

| 路径 | 契约 |
|---|---|
| `GET /api/ca.crt` | 仅提供当前单张公共 DER，类型 `application/pkix-cert`，上限 16 KiB。无文件名参数，禁止目录浏览 |
| `POST /api/v2/pair` | 在已核实指纹的 TLS 通道内兑换一次性配对码，返回设备 ID 与高熵随机 token。配对窗建议 120 秒、8 位随机码、累计失败 5 次关闭，单次成功即作废 |
| `GET /api/v2/session` | 设备 Bearer 鉴权，返回 boot_id、会话 ID、IRC 状态、最近处理序号、决策及重连提示，不暴露管理数据 |
| `POST /api/v2/frame` | 同一鉴权，请求含 `session_id, seq, layout_revision, hp_stats.bars[4], purple_ratio`，有图另带 `image_b64, ext=".png"`。无图即心跳。返回 202 与 frame_id，客户端通过 session 取异步结果 |

严格检查类型、有限数、0–1 比例、四条顺序、PNG 文件头与解码尺寸。建议请求 ≤4 MiB、解码 ≤400 万像素且边长不超过 OCR 引擎上限，超限返回 413。拒绝重放、失效会话和非 PNG，限流返回 429。禁止公网映射、任意文件上传、远程模拟或远程手投。默认不持久化图片、OCR 原文、用户昵称、请求头或 LLM 内容。

## 7. 客户端状态机与信任边界

### 7.1 组件与路径

| 模块 | 权限与职责 |
|---|---|
| `MainForm / Tray / SessionCoordinator` | 原登录用户。显示地址、指纹、连接灯、TUN 提醒、调整框、暂停、恢复和退出。单实例，重复双击唤回。最小化可进托盘，× 与托盘退出执行同一个 CloseAsync |
| `PairingClient / UploadPump` | 原用户。直连固定地址，校验证书、配对、保存令牌、上报和退避。网络不可用不阻塞退出 |
| `LayoutStore / OverlayForm / CaptureLoop` | 原用户。显示器配置、框体编辑、GDI 抓图和统计。仅采集定义的五区，不注入、不读游戏内存、不模拟键盘 |
| `ProxyLease / UserJournal` | 原用户。唯一允许写 HKCU 的模块。`%LOCALAPPDATA%\VermintwitchDirector\Client\` 保存布局、受保护配对信息和用户级恢复日志 |
| `MachineBroker / MachineJournal` | 同 exe 的提权实例。只处理已批准的固定 Root、hosts、DNS 操作。`%ProgramData%\VermintwitchDirector\Recovery\` 由管理员创建并校验 ACL，仅管理员和 SYSTEM 可写。记录机器事务与证书归属 |

```text
启动 → 检测本机未结事务 → 有残留 → 恢复或显示冲突 → 清洁
                      → 无残留 ──────────────────→ 清洁
清洁 → 读配置 / 检查 Root → 配对或重验 → 预检 → 按需 UAC → 写前快照
     → 签入缺失证书 → 写 hosts → 应用代理例外 → 刷 DNS 与验证 → 就绪采集
就绪 ⇄ 调整框（暂停上传）       就绪 ⇄ 断网退避（提示检查游戏重连）
任意状态点 × / 写入失败 → 停止采集和发送 → 幂等还原 → 已清理退出
                                            ↘ 冲突或失败 → 留档 / 一键重试
```

恢复优先于联网和新建事务。启动即读已有配对指纹和本机 Root，可离线校准或清理。新会话连不上服务端时不写系统。运行中掉线按 1/2/4/8/15 秒封顶退避，丢弃积压，不反复改系统设置。连续掉线提示“一键还原并退出”。客户端退出不保证其他程序已建立的 TCP 立即断开，提示先在游戏中断开 Twitch。

### 7.2 首次配对、自动签入和换证

1. 导演机每个安装实例独立产生一套密钥。沿用单张自签、自用作 TLS 证书的模式。新证书 SAN 只含 `api.twitch.tv`，迁移旧证仅额外容许原来的 `127.0.0.1`。校验时间、Subject、Issuer、自签名、SAN 精确集合、CA 和路径长度、KeyUsage、serverAuth 及公私钥匹配。材料缺损时停止相关监听并提示恢复或显式换证，切勿隐式重生成。
2. 导演机本机管理页显示 **对 X.509 DER 求 SHA-256 的完整 64 位十六进制指纹**、IP、端口与一次性配对码。支持通过可信渠道复制配对串。首次客户端须从导演机屏幕核对完整指纹或导入可信配对串，不能用同一未经验证连接返回的指纹自证。短配对码仅授权设备，不能替代指纹。
3. 游戏机对选定 IP:8765 使用专用 HTTPS 客户端，连接回调直拨该 IP，TLS TargetHost/SNI 与请求主机为 `api.twitch.tv`，禁代理、重定向、自动回退明文。首次未安装 Root 时仅在该专用连接用已独立取得的指纹和预期证书属性验证自签对端，拒绝名称不符、过期或其他证书。绝不设置全局跳过 TLS 验证。取 `/api/ca.crt` 后核对响应 DER、TLS 对端与预期指纹三者一致，只允许单张公共证书，拒绝 PFX、私钥、多证和额外域名。再交换配对码。服务端存令牌摘要，客户端用当前用户 DPAPI 保护令牌。
4. 用 `X509Store(StoreName.Root, StoreLocation.LocalMachine)` 先只读枚举，按主题辅助定位，逐张算 DER SHA-256。**同指纹且属性合法直接跳过，不因证书重复提权或弹窗。** 同主题异指纹视为冲突，展示新旧指纹，必须经重新核验，绝不按主题删除或静默替换。即使已安装也要验证本次服务器身份。已配对且证书缺失时按固定指纹自动取回，写入前在提权端再次查重，写后重读核实。
5. 仅成功新装且归属记录完整的证书允许自动卸载。记录 `preexisting, installedByUs, sha256, installedAt, keepOnExit`。预置、V1 遗留、来源不明或写入中断且归属不清的一律保留并提示。默认建议退出卸载本次新增的根，可勾选保留以便下次跳过。保留时在独立清单中保留归属和“卸载本应用证书”入口。换证需人工核对新指纹、撤销旧令牌、重配对，旧根只按归属清理。
6. **系统级风险须在首次配对页明示。** [LocalMachine Root](https://learn.microsoft.com/en-us/windows-hardware/drivers/install/trusted-root-certification-authorities-certificate-store) 改变整机信任。SAN 和 `path_length=0` 不能保证持钥人只能为该域签发证书。hosts 也会影响其他访问这两个地址的程序。只在自有、可信专用网络使用，运行期间避免其他 Twitch 客户端。服务端私钥按账户 ACL + 当前用户 DPAPI 或受保护的加密 PEM 保存，TLS 加载时只在内存解密或传密码，禁止落明文临时文件、提供签发接口或跨机共享私钥。泄露时停用受影响配对、移除对应信任并重新生成。IRC 6667 按游戏要求为明文，只允许游戏机来源，忽略且不记录 PASS、认证头或聊天内容。

### 7.3 提权与权限分离

先在普通进程完成预检和差异计算。只有 Root、hosts 等机器状态实际需要更改或有机器残留时才通过 `ShellExecuteEx` 的 `runas` 启动同一已验证 exe 的内部助手模式。用户无需输入命令参数。[Windows UAC](https://learn.microsoft.com/en-us/windows/security/application-security/application-control/user-account-control/how-it-works) 的同意或凭据交互不可省略。用户拒绝则不进入应用阶段，仍可校准。证书已存在时，hosts 写入仍可能触发一次 UAC。

- 主窗保持原登录用户上下文，即使输入另一管理员的凭据，代理仍由原用户处理。助手活到退出清理结束，避免正常退出再次提权。机器级互斥锁跨登录会话防并发覆盖。第二个用户遇到活动事务只读提示，不接管。
- 限本机命名管道，显式限制原用户、管理员和 SYSTEM，验证对端进程、会话、映像、随机挑战和事务 ID，拒绝远程及重放。内部启动参数只用于定位会话，不含密钥。助手只支持预检、应用、核验、回滚和退出，不接受任意命令、路径、注册表项或任意证书。首配指纹与变更摘要由可信提权界面确认并固定到受保护记录，后续只接受已授权配置。
- 机器日志是特权恢复依据，不信任用户目录里的机器写入指令。固定文件位置，拒绝重解析点、异常 ACL、未知版本与损坏日志。普通进程持有用户快照，不让助手以管理员身份写自己的 HKCU。父进程意外结束时助手尝试回滚机器改动，用户改动留给同一 SID 下次恢复。

## 8. 可逆系统配置事务

### 8.1 先持久化，再修改

两个日志以同一 `tx_id` 关联。每份记录 `schema, tx_id, owner_sid, pid, process_start, phase, created_at, steps[]`。步骤含 `resource, before, intended_after, observed_after, status, error`。敏感原值与备份限制访问，普通日志只写脱敏摘要。机器侧仅向原用户提供可读的待恢复状态指示，正式记录的完整性由助手检查。

```text
PREPARED → APPLYING → ACTIVE → RESTORING → RESTORED
                ↘ 失败 → RESTORING → CONFLICT / RETRY_REQUIRED
单步    PLANNED → 写入 → 校验实值 → APPLIED → 还原 → 核验 → REVERTED
```

两端先刷盘确认 PREPARED 才允许首个副作用。每步写前记录预期结果，同目录临时文件、刷盘和原子替换，完成后记实际值。写前重新读取基线，有变化就中止并重算，禁止拿旧快照硬写。崩溃可能发生在写完但尚未标 APPLIED 之间，恢复时同时看实值和意图，不能只看步骤标志。

| 资源 | 写入规则 | 正常退出与异常恢复 |
|---|---|---|
| Root | 按第 7 节查重和精确写入 | 原已存在不动。只卸载可证明归属且明确选择清理的相同 DER 证书。已不存在视为完成 |
| hosts | 快照原始字节、散列、编码/BOM、换行、末尾换行、后像散列及自有块精确字节 | 当前等于后像时逐字节恢复原文件。外部改过则只移除唯一且完整匹配的自有块，保留其他字节。块被编辑、重复或归属不清进入冲突 |
| ProxyOverride | 记录原用户 SID、值存在性、注册表类型、未展开原值、写后值、实际新增项 | 当前仍为后像则按原类型和原值还原，原先不存在则仅删该值。外部改过则显示三方差异，未经确认不覆盖 |
| DNS 与通知 | 记录需刷新标志 | 应用、恢复后均刷新 DNS，代理变更通知 WinINet。失败独立重试，不因某一步失败跳过其余清理 |

### 8.2 hosts 和 DNS 的具体规则

- 只读解析 `%SystemRoot%\System32\drivers\etc\hosts`，按注释前的完整别名逐项匹配，覆盖多域行、IPv4/IPv6、制表符和大小写。已有一致映射借用并记 `owned=false`。存在不同映射、V1 标记或不可识别编码时展示冲突，禁止直接删整行。新地址必须为选定可信网络的合法单个 IP，拒绝换行和附加字段。
- 只为缺失域名追加唯一块。记录为衔接无末尾换行文件额外插入的分隔符。采用互斥、短时文件锁和替换前重新核对散列，保持原 ACL、编码和换行。替换后再校验，文件被锁或有竞争就停止修改并保留可恢复快照。外部编辑时无法确认分隔符归属则保留分隔符。

```text
# BEGIN VermintwitchDirector V2 <tx_id>
192.168.50.207 api.twitch.tv
192.168.50.207 irc.chat.twitch.tv
# END VermintwitchDirector V2 <tx_id>
```

- 通过固定系统路径无窗调用 `ipconfig.exe /flushdns` 并检查退出码。应用后验证系统解析目标、443 的 Schannel 主机名和正常系统信任、两步 JSON，并单独标识探测流量。不要用伪造 JOIN 把面板置为已连接。恢复后检查自有块消失和刷新结果，离线时不要把外网 DNS 不通误判为 hosts 残留。

### 8.3 ProxyOverride 的具体规则

操作路径仅限 `HKCU\Software\Microsoft\Windows\CurrentVersion\Internet Settings\ProxyOverride`。以原始值读取，保留 REG_SZ / REG_EXPAND_SZ 未展开文本、空串和“值不存在”的区别。其他类型或策略锁定时只提示。不改 ProxyEnable、ProxyServer、PAC、WinHTTP、系统音量或代理软件配置。

1. 系统代理开启且需绕过时，按分号拆分，以 trim 后的不区分大小写完整项比较。保留其他项的原始顺序、通配符与内容，不使用子串匹配。仅追加缺项，已存在的 `<local>` 收拢到末尾。原值为空时沿用原型在末尾补 `<local>`，非空且原来没有它时避免扩大绕过范围。例 `intranet;<local>` → `intranet;api.twitch.tv;irc.chat.twitch.tv;<local>`。
2. 值未变化则不写。写入和还原后调用 `InternetSetOption` 的 `INTERNET_OPTION_SETTINGS_CHANGED` 与 `INTERNET_OPTION_REFRESH`，检查返回值并提示游戏可能需要重连。[WinINet 选项说明](https://learn.microsoft.com/en-us/windows/win32/wininet/option-flags)
3. 代理运行中改写后，按原值、我方写后值、当前值展示差异，提供“保留当前”或“仅移除本次新增项”的预览，不能证明归属的项交由用户选择。代理关闭时跳过写入，运行中开代理可点重新检测。发现本地代理或连接异常时常显“如开启 Clash/Mihomo TUN，请在代理软件排除 api.twitch.tv 和 irc.chat.twitch.tv”，不承诺注册表绕过 TUN。

### 8.4 退出、强杀与断电

点 ×、托盘退出、配置中取消、会话结束都进入同一可重复调用的还原流程。先禁止新采集和新写入，关闭遮罩，取消网络任务。再按逆序恢复代理和 hosts、刷新 DNS，最后执行证书策略。正常关闭窗体先拦截关闭消息，显示清理进度，全部核验后自动退出。关机通知只尽力清理，不能依赖 finally。超时或失败明确显示未完成项与“重试 / 保留记录退出”。

下次启动先用 PID、启动时间、互斥锁和助手存活判断残留，不能单看 PID。对已失主的事务逐项处理。实值等于原值则标完成，等于确定的我方后像则回滚，其余按表中合并或显示冲突。用户身份不符时不碰其他用户 HKCU。只要存在未决冲突就不覆盖原事务，不开启新改写。完成后删除敏感快照，仅留最小结果和保留证书归属清单。强杀或断电后可能持续重定向到下一次启动，界面必须如实告知。首版不安装后台服务或计划任务。

## 9. TopMost 五框校准与采集

### 9.1 用户操作和坐标

1. “调整框位置”先冻结当前采集版本，停止图像上报，清空待发帧，原布局复制为草稿。立即发暂停心跳，服务端撤销旧版在途提案。恢复心跳带新布局版本，低版本帧一律丢弃。可在未配对、未授权系统更改时独立进入。选择游戏所在屏幕，默认主屏，提示使用无边框窗口化。独占全屏、UAC 安全桌面或更高优先级窗口可能遮挡普通 TopMost。
2. 为所选显示器创建一个 `FormBorderStyle.None`、`TopMost=true`、不入任务栏的半透明窗口，覆盖完整 `Screen.Bounds`，含任务栏区域。自绘双缓冲，轻暗背景、洋红投票框、绿色 P1–P3、青色 P4 自身，标签置框外。工具条含显示器、还原默认、撤销、保存、取消。校准时捕获输入，正常运行完全销毁遮罩，不留透明窗口拦截游戏。
3. 鼠标按下先命中选中框的四角与四边，再命中内部移动区，重叠时可 Tab 切换。细血条把手画在框外，中心保留移动区域，命中半径按 DPI 缩放。记录初始鼠标屏幕坐标及初始矩形，`Capture=true`，每次按总位移更新，缩放时固定对边。鼠标释放结束拖动，捕获丢失回到上次稳定草稿。方向键微调 1 物理像素，Shift 加速，Enter 保存，Esc 取消。
4. 进程在创建任何窗口前启用 [Per-Monitor V2](https://learn.microsoft.com/en-us/windows/win32/hidpi/high-dpi-desktop-application-development-on-windows)。矩形计算与采集共用 `LayoutTransform`，均用物理像素。仅字体和把手按 DPI 缩放。令显示器边界为 `(L,T,W,H)`，允许负原点，使用下式，右下边排他。

```text
left  = L + round(x * W)           top    = T + round(y * H)
right = L + round((x + w) * W)     bottom = T + round((y + h) * H)
x = (left - L) / W                 y = (top - T) / H
w = (right - left) / W             h = (bottom - top) / H
```

5. 裁切至屏内，投票框建议最小 160×60、血条 24×4 物理像素。校验五框齐全、数值有限、宽高为正、边界 ≤1，P4 提醒避开紫色大招。布局按显示器稳定标识、分辨率和宽高比存为 `layouts.json`，保留双精度归一化值、`layout_revision` 与上次可用版本。默认直接取第 2 节原值，未拖动的框不做重复量化。
6. 保存先原子写盘，成功后一次替换五框快照并递增版本。失败留在编辑页。隐藏窗口，等桌面合成完成并丢弃首帧，重置亮度基线，再恢复之前的采集状态。取消丢弃草稿。显示器热拔插、DPI 或分辨率变化时暂停并重算，找不到目标屏则请求重选，不向新屏盲发截图。

### 9.2 抓图、判断与上报基线

| 环节 | 首版复现条件 |
|---|---|
| 采集 | `Graphics.CopyFromScreen` 只抓五个矩形，`LockBits` 按 stride 读取像素，明确 BGR 通道顺序。复用缓冲并释放 GDI 资源。无边框游戏不在前台、锁屏、校准或切出桌面时暂停截图，心跳带暂停原因 |
| 血条 | 每条约 40×6 个采样点。绿条 `G>105, G-R>25, G-B>15`，临时白血三通道均 >185，红条 `R>150, G<80, B<80`。`ratio=(绿或白)/总数`，`down=红占比>0.25 或 ratio<0.05`。保留三位小数，显示“倒地/危或无数据”。取图失败报告未知，不把失败伪装成四人倒地。满血无需归一到 100% |
| 投票图标 | 第 2 节范围相对**投票裁片**，双轴步长 2 px，紫色判定 `B>145, R>70, B-G>40, R-G>12`。紫色占比以该密集区为分母 |
| 图像变化 | 独立 32×16 亮度网格，按 `(R+G+B)/3` 计算相邻帧平均绝对差。首次有效帧主动送检，后续 `purple_ratio>=0.003` **或** `diff>=14` 触发。稀疏网格只检测变化 |
| 节流 | 采集周期 1200 ms，无图每 4 秒发一次血量心跳。上传异步、单飞、等待位只保留最新帧。仅投票区编码 PNG，四根血条只上传数字。支持本机临时预览，不自动留存全屏截图 |

## 10. 分阶段落地与验证

所有阶段均为后续开发计划。本轮不运行 V1、不启动测试服务、不写实际系统配置。首轮开发在独立目录和 VM 中，用回环临时端口、临时证书、伪造注册表与 hosts 适配器。生产 443/6667/8765 保持不动。

| 阶段 | 实施范围 | 完成条件 |
|---|---|---|
| P0 基线与技术验证 | 在隔离副本运行现有三组测试，冻结样例输出。准备脱敏横排、纵排、粘连、紫图标与满血裁片。验证 WinForms 单文件启动、PowerShell 无窗 OCR 和 .NET 10 构建 | 保留 V1 结果记录，确认目标 Windows 版本、OCR 语言包和发布路径。任何未通过的环境明确列为不支持 |
| P1 服务端核心 | 抽取协议适配器、规则、配置、内置词表和决策协调器。模拟时钟、随机源、IRC 和超时 LLM | 两次 GET 均为指定 JSON，空握手 0 次 200。分段 JOIN、PING、频道跟随、A–E 字节一致。词表转换无丢失，四性格和原测试通过 |
| P2 服务端 GUI 与接口 | 分开管理与收图，加入配对、热更、密钥保护、监听差异预览 | 保持同一 IRC socket 连续做 100 次词条及性格修改，PONG 持续、无重连、下一轮生效。检查陈旧 ETag、断电写盘、恶意文本、缺权限、禁用 LLM 零外发、超时回退与手动覆盖 |
| P3 客户端校准与上报 | 先实现无提权 GUI、回放采集、五框、配对与受控测试接收端 | 1080p/1440p/4K、100%/125%/150%/200%、负坐标副屏及切屏测试。保存重开偏差 ≤1 px，取消零变化，校准遮罩入图 0 次，血量和触发结果与脚本对照 |
| P4 系统事务 | 先用内存适配器逐步注入故障，再在可回滚 Windows VM 用真实 Root/hosts/HKCU | 每步写前、写后未记账、还原中分别中断。下次启动可恢复，连续清理两次结果相同。UAC 拒绝、另一管理员凭据、父进程强杀、断电、DNS 失败、助手失联、文件锁均有明确结果 |
| P5 双机联调与打包 | 干净游戏机只拷客户端 exe，导演机只拷服务端 exe。显式安排独立测试机或维护窗口 | 双击无黑框，无 Python 或共享 .NET 依赖。真机 Schannel 和两步请求、JOIN、实战一轮一票、调框、热更、退出全链路通过。测试环境重启服务端后两端提示重连。持续运行 2 小时检查内存、句柄、延迟、队列与临时图残留 |

**专项回归必须覆盖以下组合。**

- 去重在 0.72 / 0.70 边界、任一个单独命中、窗口内外、不同冷却、选项粘连与抖动下按第 5 节判定。无连接、模拟、暂停、延迟 LLM 回复和手动抢先不产生额外票。不同帧命中重叠关键词时保留可解释评分。
- 证书覆盖首次安装、已存在不写、同名不同指纹、篡改、过期、私钥误传、旧证含回环 SAN、保留与卸载。检查被替换的配对端点、已撤销 token 及 LAN 访问管理接口都被拒绝。卸载不得影响其他根。
- hosts 覆盖 BOM、CRLF/LF、末尾无换行、多别名、原有两域、V1 标记、用户追加和块被改写。代理覆盖关闭、空值、无值、混合大小写、`<local>` 不在末尾、既有单域、通配符、第三方重写和 Clash TUN。无冲突时 hosts 逐字节相同，注册表类型、存在性与原文相同。有冲突时外部新增内容零丢失。
- 发布报告列出测试机版本、OCR 语言、两文件大小、首次和再次启动耗时、每帧耗时 P50/P95、构建版本及 SHA-256。排查发行物、日志和崩溃包，确保无现场私钥、令牌、API Key 或截图。签名可用时对最终二进制做 Authenticode 签名并复验。

### 切换与回退

1. 迁移向导只读导入 V1 两份 JSON，字段白名单映射 `control_port → ingest_port`，复用已校准坐标、阈值和性格。提醒 8765 已改为 HTTPS。旧 IP 必须与当前网卡核对，旧 LLM 密钥需安全导入或重新填写，默认保持关闭。
2. 同一导演机可经明确选择复用原单证和配套私钥，先验证再写入 V2 独立受保护目录，原文件不动。不能证明一致就重新配对。V1 已有 Root 视为外部证书。V1 未备份的历史 hosts/代理原值无法推算，迁移页列出现状，用户确认基线后再开始 V2 事务。
3. 真正切换在后续维护窗口进行，用户结束旧会话并释放相关端口后才启用 V2，禁止并行争用。失败时先用 V2 客户端清理并核对系统差异，再退出 V2 服务，按原方案重新启用 V1 并在游戏内重连。两套状态文件互不覆盖。

## 11. 待用户确认的产品决策

| 决策 | 建议默认 | 影响 |
|---|---|---|
| 退出是否保留本应用新装的根 | 默认卸载，可勾选保留 | 默认缩短整机信任时长。保留后可跳过同指纹证书写入，hosts 仍可能要求 UAC |
| 现有导演机身份 | 同机验证通过后复用原证书，其他机器独立生成 | 减少旧客户端信任变更。选择新证须重新核对指纹并单独处理旧信任 |
| 管理范围与规模 | 本机管理、单个活动游戏机、可信 Private LAN | 如需手机管理或多机独立投票，需另定认证、频道映射和逐机决策隔离 |
| 异常退出恢复时机 | 助手尽力立即还原，断电后下次启动优先修复 | 若要求开机即恢复且无需启动客户端，需另外评审常驻权限或系统任务 |
| 目标平台与构建 | Windows x64、.NET 10 LTS、自包含客户端、Python 单文件服务端 | 构建环境需补 SDK 与 PyInstaller。确认两台目标系统及中文 OCR 可用性后确定支持范围 |
| 词条重叠策略 | 沿用 V1 累加并显示预览 | 改为最长匹配会改变部分旧事件分值，需单独回放验收 |

上述默认值可供隔离开发和测试使用。正式切换、迁移私钥或修改用户系统设置均不在本次文档工作范围内。
