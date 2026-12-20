# 可选：在本机（导演服务器）以管理员身份运行，仅在专用局域网（Private）配置下放行 443 / 6667 / 8765 入站
$ErrorActionPreference = 'Stop'

$isAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $isAdmin) {
    Write-Error "请用管理员权限运行此脚本。"
    exit 1
}

$rules = @(
    @{ Name = 'VermintwitchDirector-API-443'; Port = 443 },
    @{ Name = 'VermintwitchDirector-IRC-6667'; Port = 6667 },
    @{ Name = 'VermintwitchDirector-Web-8765'; Port = 8765 }
)

foreach ($r in $rules) {
    if (Get-NetFirewallRule -DisplayName $r.Name -ErrorAction SilentlyContinue) {
        Remove-NetFirewallRule -DisplayName $r.Name | Out-Null
    }
    New-NetFirewallRule -DisplayName $r.Name -Direction Inbound -Action Allow -Protocol TCP -LocalPort $r.Port -Profile Private | Out-Null
    Write-Host "[OK] 已放行入站 TCP $($r.Port) ($($r.Name))" -ForegroundColor Green
}
