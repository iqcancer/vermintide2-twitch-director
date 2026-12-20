param(
    [switch]$KeepCert
)

$ErrorActionPreference = 'Stop'

$isAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $isAdmin) {
    Write-Error "请用管理员权限运行此脚本。"
    exit 1
}

$hostsPath = Join-Path $env:WINDIR 'System32\drivers\etc\hosts'
$lines = Get-Content -LiteralPath $hostsPath -Encoding UTF8 -ErrorAction SilentlyContinue
if ($null -ne $lines) {
    $filtered = $lines | Where-Object { $_ -notmatch 'VermintwitchDirector' }
    [System.IO.File]::WriteAllLines($hostsPath, [string[]]$filtered, (New-Object System.Text.UTF8Encoding($false)))
}
ipconfig /flushdns | Out-Null
Write-Host "[OK] 已清理 hosts 中的 VermintwitchDirector 条目并刷新 DNS" -ForegroundColor Green

if (-not $KeepCert) {
    Get-ChildItem Cert:\LocalMachine\Root | Where-Object { $_.Subject -match 'VermintwitchDirector' } | Remove-Item -Force -ErrorAction SilentlyContinue
    Write-Host "[OK] 已移除 VermintwitchDirector Root CA 根证书" -ForegroundColor Green
} else {
    Write-Host "[跳过] 保留了 VermintwitchDirector Root CA 根证书" -ForegroundColor Yellow
}
