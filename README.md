# Vermintide 2 Twitch AI Director (`vermintide2-twitch-director`)

《战锤：末世鼠疫 2》（Warhammer: Vermintide 2）局域网 **Twitch 互动导演台**——不用开直播、不用显卡显存、零 API 成本、不碰游戏进程和内存（正式服可用）。

游戏机负责采集屏幕上的 Twitch 投票弹窗与队友血条，导演机内置离线 **RapidOCR（PP-OCRv6 纯 CPU）** 看懂选项，并结合队伍血量与 231 条内置词典（支持现场一键收编与热更新）自动投票（也预留了可选的 OpenAI 兼容纯文本大模型接口）。

---

## 快速上手（推荐 V2.1.1 双单文件版）

直接前往本仓库右侧 **[Releases (`v2.1.1`)](https://github.com/iqcancer/vermintide2-twitch-director/releases)** 下载成品：

- **`DirectorServer.exe`**：放导演机（局域网另一台电脑），双击无黑框启动，内置离线 RapidOCR 模型（无需 Windows OCR 语言包），管理台固定 `http://127.0.0.1:8766`，内置 231 条词典、现场 `+有利 / +不利` 一键收编与热更新（不断游戏 IRC 连接）。
- **`DirectorClient.exe`**：放游戏机（`.NET 10` 自包含单文件，**零 Python / 零 .NET 依赖**），支持证书指纹核对与自动签入（同指纹自动跳过）、`TopMost` 半透明五框拖拽缩放校准、按列抗数字干扰血量检测，以及**关闭即自动还原 `hosts` / 系统代理绕过 / DNS / 新装根证书**（含异常中断残留自检恢复）。
- **`vermintide2-twitch-director-v2.1.1.rar`**：一键整合包，内含上述两个程序以及双格式人类可读说明。

### 文档导航
- 完整中文上手指南：[docs/使用说明.md](docs/%E4%BD%BF%E7%94%A8%E8%AF%B4%E6%98%8E.md) · Word 版：[docs/使用说明.docx](docs/%E4%BD%BF%E7%94%A8%E8%AF%B4%E6%98%8E.docx)
- V2 精简部署说明：[v2/README_V2.md](v2/README_V2.md)
- V2 架构设计与安全边界：[ARCHITECTURE_V2.md](ARCHITECTURE_V2.md)

---

## 仓库目录结构

```text
.
├── v2/                     # V2 正式版源码（推荐）
│   ├── server/             # Python 服务端（模拟 Helix 443 + IRC 6667 + 局域网 HTTPS 8765 + 本机管理台 8766）
│   ├── client/             # C# .NET 10 WinForms 客户端（单文件自包含、TopMost 五框校准、可逆系统事务）
│   ├── tests/              # 服务端与无头浏览器集成测试
│   └── build-v2.ps1        # 一键构建与自检脚本
├── docs/                   # 人类可读使用说明（Markdown + Word .docx）
├── ARCHITECTURE_V2.md      # V2 完整架构设计文档
├── server.py / director.py / ocr_worker.py / certs.py  # 早期 V1 脚本原型（仅供参考）
└── client_kit/             # 早期 V1 PowerShell 客户端脚本（仅供参考）
```

## 安全与使用提示

- 本工具仅适用于**自有、可信的局域网环境**，请勿将 `443 / 6667 / 8765` 暴露到公网；管理台固定绑定 `127.0.0.1:8766`。
- 服务端私钥只在导演机本机生成并受本用户保护，客户端仅校对并签入单张公共自签名根证书（避免 Windows Schannel 吊销检查失败）。
- 若游戏机运行了代理软件的 **TUN / 虚拟网卡模式**（如 Clash / Mihomo TUN），请在代理软件侧手动排除 `api.twitch.tv` 和 `irc.chat.twitch.tv`。
- 两个发行 EXE 未购买商业代码签名，首次运行前请核对 Release 页面公布的 SHA-256 校验值。
