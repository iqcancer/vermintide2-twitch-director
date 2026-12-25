# Vermintide 2 Twitch AI Director (`vermintide2-twitch-director`)

《战锤：末世鼠疫 2》（Warhammer: Vermintide 2）局域网 **Twitch 互动导演台**——不用开直播、不用显卡显存、零 API 成本。支持**正式服无侵入 OCR 模式**与 **Mod 服直读模式（`MutiTwitch`）**双路线：

- **正式服 OCR 模式（不碰游戏进程和内存）**：游戏机采集投票弹窗与 1–16 人血条，导演机内置离线 **RapidOCR（PP-OCRv6 纯 CPU）** 识别选项并结合血量与词典自动投票。
- **Mod 服直读模式（推荐，仅房主安装 `MutiTwitch`）**：集成 Mod 服 Twitch 解锁、局域网明文直连（无需 `DirectorClient` / 证书 / `hosts`）、实时直读原生事件模板 ID / 血量 / 弹药 / 道具 / 书籍 / Buff / Boss / 混沌荒原地图节点与金币、多人（5–16 人）独立单/双目标精准结算、1–5 英雄四选一头像与双中奖横幅、原生赠送音效与弹窗（满格安全掉落），以及非玩家系统公屏播报。

---

## V2.2 核心特性

- **双引擎智能导演**：内置原生模板 ID 词典与智能局势评分引擎，同时保留可选的 OpenAI 兼容纯文本 LLM 接口（超时或异常自动回退本地规则）。
- **混沌荒原（Chaos Wastes）动态路线评分**：按诅咒、词缀、赐福、祭坛类型与队内金币实时计算路线优劣，不再用静态地图名硬判。
- **可自定义导演发言模板**：管理页支持分别配置好/坏/中性/荒原四组随机台词池并热更新，可搭配系统公屏播报。
- **单文件双端分发 + 轻量 Mod**：
  - **`DirectorServer.exe`**：放导演机，双击无黑框启动，内置离线 RapidOCR 模型，管理台固定 `http://127.0.0.1:8766`，支持局域网 Mod 直连端口 `8767` 与 IRC `6667` / Helix `443` / 收图 `8765`。
  - **`DirectorClient.exe`**：放游戏机（正式服 OCR 或 Hosts 模式用，`.NET 10` 自包含单文件，零依赖），支持 1–16 人框校准、证书指纹核对与关闭自动还原系统事务。
  - **`v2/mod/mutitwitch/`**：放游戏机 Modded Realm（仅房主安装，排在 VMF 之后），通过 `/director_host <导演机IP> 8767 6667` 直连导演机。

### 文档导航
- V2 部署与使用说明：[v2/README_V2.md](v2/README_V2.md)
- `MutiTwitch` 房主端 Mod 说明与编译指南：[v2/mod/mutitwitch/README.md](v2/mod/mutitwitch/README.md)
- 正式服 OCR 完整中文上手指南：[docs/使用说明.md](docs/%E4%BD%BF%E7%94%A8%E8%AF%B4%E6%98%8E.md) · Word 版：[docs/使用说明.docx](docs/%E4%BD%BF%E7%94%A8%E8%AF%B4%E6%98%8E.docx)
- V2 架构设计与安全边界：[ARCHITECTURE_V2.md](ARCHITECTURE_V2.md)

---

## 仓库目录结构

```text
.
├── v2/                     # V2 正式版源码（推荐）
│   ├── server/             # Python 服务端（Helix 443 + IRC 6667 + 收图 8765 + Mod 直连 8767 + 本机管理台 8766）
│   ├── client/             # C# .NET 10 WinForms 客户端（单文件自包含、1–16 人 TopMost 校准、可逆系统事务）
│   ├── mod/mutitwitch/     # 鼠疫 2 Modded Realm 房主端直读与多人目标结算 Mod
│   ├── tests/              # 服务端、无头浏览器与 Lua 5.1 (lupa) Mod 集成测试
│   └── build-v2.ps1        # 一键构建与自检脚本
├── docs/                   # 正式服 OCR 图文使用说明（Markdown + Word .docx）
├── ARCHITECTURE_V2.md      # V2 完整架构设计文档
├── server.py / director.py / ocr_worker.py / certs.py  # 早期 V1 脚本原型（仅供参考）
└── client_kit/             # 早期 V1 PowerShell 客户端脚本（仅供参考）
```

## 安全与使用提示

- 本工具仅适用于**自有、可信的局域网环境**，请勿将 `443 / 6667 / 8765 / 8767` 暴露到公网；管理台固定绑定 `127.0.0.1:8766`。
- 服务端私钥只在导演机本机生成并受本用户保护，客户端仅校对并签入单张公共自签名根证书（避免 Windows Schannel 吊销检查失败）。
- 若游戏机运行了代理软件的 **TUN / 虚拟网卡模式**（如 Clash / Mihomo TUN），请在 Hosts 模式下手动排除 `api.twitch.tv` 和 `irc.chat.twitch.tv`；Mod 服使用局域网直连（`8767 / 6667`）时无需配置 `hosts` 或证书。
- 发行 EXE 未购买商业代码签名，首次运行前请核对 Release 页面或打包目录公布的 SHA-256 校验值。
