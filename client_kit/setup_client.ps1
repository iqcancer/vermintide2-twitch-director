param(
    [string]$ServerIp = "",
    [switch]$AddProxyBypass
)

$ErrorActionPreference = 'Stop'

# Ensure running as Administrator
$isAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $isAdmin) {
    Write-Error "请用管理员权限运行此脚本（右键 PowerShell -> 以管理员身份运行）。"
    exit 1
}

$scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$cfgPath = Join-Path $scriptDir 'client_config.json'
$cfg = Get-Content -LiteralPath $cfgPath -Raw -Encoding UTF8 | ConvertFrom-Json
if ([string]::IsNullOrWhiteSpace($ServerIp)) {
    $ServerIp = [string]$cfg.server_ip
}

$caPath = Join-Path $scriptDir 'ca.crt'
if (-not (Test-Path -LiteralPath $caPath)) {
    Write-Error "找不到 ca.crt：$caPath（请先在导演服务器运行一次 certs.py 或 server.py 生成，并把 ca.crt 一起拷过来）"
    exit 1
}

# 1. Install public root CA (no private key is ever placed on the game machine)
Get-ChildItem Cert:\LocalMachine\Root | Where-Object { $_.Subject -match 'VermintwitchDirector' } | Remove-Item -Force -ErrorAction SilentlyContinue
Import-Certificate -FilePath $caPath -CertStoreLocation 'Cert:\LocalMachine\Root' | Out-Null
Write-Host "[OK] 已安装公共根证书 VermintwitchDirector Root CA" -ForegroundColor Green

# 2. Update hosts file
$hostsPath = Join-Path $env:WINDIR 'System32\drivers\etc\hosts'
$lines = Get-Content -LiteralPath $hostsPath -Encoding UTF8 -ErrorAction SilentlyContinue
if ($null -eq $lines) { $lines = @() }
$filtered = $lines | Where-Object {
    $_ -notmatch 'VermintwitchDirector' -and
    $_ -notmatch '^\s*\S+\s+(api\.twitch\.tv|irc\.chat\.twitch\.tv)\s*$'
}
$filtered += "$ServerIp api.twitch.tv # VermintwitchDirector"
$filtered += "$ServerIp irc.chat.twitch.tv # VermintwitchDirector"
[System.IO.File]::WriteAllLines($hostsPath, [string[]]$filtered, (New-Object System.Text.UTF8Encoding($false)))
ipconfig /flushdns | Out-Null
Write-Host "[OK] 已将 api.twitch.tv 和 irc.chat.twitch.tv 指向 $ServerIp 并刷新 DNS" -ForegroundColor Green

# 3. Check system proxy (e.g. 127.0.0.1:7890)
$inetKey = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Internet Settings'
$proxyEnable = (Get-ItemProperty -Path $inetKey -Name ProxyEnable -ErrorAction SilentlyContinue).ProxyEnable
$proxyServer = (Get-ItemProperty -Path $inetKey -Name ProxyServer -ErrorAction SilentlyContinue).ProxyServer
$proxyOverride = [string](Get-ItemProperty -Path $inetKey -Name ProxyOverride -ErrorAction SilentlyContinue).ProxyOverride

if ($proxyEnable -eq 1) {
    Write-Host "[提示] 检测到系统代理已开启：$proxyServer" -ForegroundColor Yellow
    $need = @('api.twitch.tv', 'irc.chat.twitch.tv') | Where-Object { $proxyOverride -notmatch [regex]::Escape($_) }
    if ($need.Count -gt 0) {
        if ($AddProxyBypass) {
            $parts = @($proxyOverride -split ';' | ForEach-Object { $_.Trim() } | Where-Object { $_ -ne '' -and $_ -ne '<local>' })
            $hasLocal = ($proxyOverride -match '<local>') -or [string]::IsNullOrWhiteSpace($proxyOverride)
            $parts += $need
            if ($hasLocal) { $parts += '<local>' }
            $newOverride = ($parts | Select-Object -Unique) -join ';'
            Set-ItemProperty -Path $inetKey -Name ProxyOverride -Value $newOverride
            Write-Host "[OK] 已将 $($need -join ', ') 加入系统代理绕过列表（保留 <local> 在末尾）" -ForegroundColor Green
        } else {
            Write-Host "[注意] 系统代理绕过列表尚未包含：$($need -join ', ')" -ForegroundColor Yellow
            Write-Host "       建议重跑时加上 -AddProxyBypass，或手动在代理软件里绕过这两个域名（若开了 TUN 模式也要把这两个域名排除）。" -ForegroundColor Yellow
        }
    } else {
        Write-Host "[OK] 系统代理绕过列表已包含 api.twitch.tv 和 irc.chat.twitch.tv" -ForegroundColor Green
    }
}

Write-Host "`n全部就绪！接下来直接（无需管理员）运行 client_agent.ps1 即可。" -ForegroundColor Cyan
