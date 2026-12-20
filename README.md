# 哈基米 · 鼠疫2 Twitch AI 导演台（零显存零成本原型）

这套原型把《战锤：末世鼠疫2》的 Twitch 投票后端搬到了本机局域网服务器，用 **Windows 自带 OCR（`zh-Hans-CN`）+ 血条像素统计 + 规则导演引擎** 实现零显存、零 API 成本、不碰游戏进程（正式服可用）的自动决断。

- **本机（导演服务器）**：运行 `server.py`（默认监听 `0.0.0.0:443` 模拟 `api.twitch.tv`、`0.0.0.0:6667` 模拟 `irc.chat.twitch.tv`、`0.0.0.0:8765` Web 控制台 + 收图接口）。
- **游戏机**：只需要把 `client_kit/` 目录拷过去，**不用装 Python**，全靠系统自带 PowerShell。

## 1. 在本机（导演服务器，当前 IP：`192.168.50.207`）启动

1. 如局域网访问被防火墙拦截，先右键以管理员身份运行一次 `setup_server_firewall.ps1`（仅在 `Private` 专用网络放行 `443 / 6667 / 8765`）。
2. 运行服务（需管理员权限监听 `443` 端口）：
   ```powershell
   python server.py
   ```
   启动会自动生成 `certs/`（服务端私钥留在本机），并把公共根证书复制到 `client_kit/ca.crt`。
3. 浏览器打开 `http://127.0.0.1:8765/` 可以看到实时连接状态、血条、OCR 原文、决断记录，也可以随时切性格或手动点 `#A`～`#E`。

## 2. 在游戏机配置（拷贝 `client_kit/` 过去，包含刚生成的 `ca.crt`）

1. 右键管理员 PowerShell 进入 `client_kit/`，执行一次：
   ```powershell
   .\setup_client.ps1 -AddProxyBypass
   ```
   它会做三件事：安装公共 `ca.crt`、把 `api.twitch.tv` 和 `irc.chat.twitch.tv` 指向 `192.168.50.207`、把这两个域名加进系统代理绕过列表（避开 `127.0.0.1:7890`）。
   > 若代理软件开了 **TUN 模式**，还需在 TUN 的域名/绕过设置里排除 `api.twitch.tv` 和 `irc.chat.twitch.tv`。
2. 游戏切到 **无边框窗口化**，进图前先用普通 PowerShell 跑校准：
   ```powershell
   .\client_agent.ps1 -Calibrate
   ```
   打开生成的 `calibrate_preview.png` 和 `vote_crop_preview.png`，确认洋红框套住 Twitch 投票弹窗、绿框套住队友/自己血条；不对就改 `client_config.json` 里的百分比坐标。
3. 正式开玩时跑抓屏端（无需管理员）：
   ```powershell
   .\client_agent.ps1
   ```
4. 游戏里进入 Twitch 栏，**频道名留空**直接点连接即可！

## 3. 玩完清理

在游戏机以管理员权限运行：
```powershell
.\cleanup_client.ps1
```
会移除 `hosts` 中的两条重定向、刷新 DNS，并卸载 `VermintwitchDirector Root CA` 根证书。

## 4. 之后想接便宜纯文本大模型（可选）

改 `config.json` 里的 `director.llm`：`enabled: true`，填入 OpenAI 兼容的 `base_url`、`api_key`、`model`。只传 OCR 文字 + 血量数字（约 150 token，不传图片），接口超时或报错会自动回落到规则导演。
