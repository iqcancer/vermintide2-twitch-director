param(
    [switch]$Calibrate,
    [switch]$ForceSend
)

$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing

$scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$cfg = Get-Content -LiteralPath (Join-Path $scriptDir 'client_config.json') -Raw -Encoding UTF8 | ConvertFrom-Json
$endpoint = "http://$($cfg.server_ip):$($cfg.control_port)/api/frame"

$bounds = [System.Windows.Forms.Screen]::PrimaryScreen.Bounds
$sw = $bounds.Width
$sh = $bounds.Height

function To-Rect($norm) {
    $x = [int][Math]::Round($norm.x * $sw)
    $y = [int][Math]::Round($norm.y * $sh)
    $w = [int][Math]::Max(8, [Math]::Round($norm.w * $sw))
    $h = [int][Math]::Max(8, [Math]::Round($norm.h * $sh))
    if ($x + $w -gt $sw) { $w = $sw - $x }
    if ($y + $h -gt $sh) { $h = $sh - $y }
    return New-Object System.Drawing.Rectangle($x, $y, $w, $h)
}

function Capture-Rect([System.Drawing.Rectangle]$rect) {
    $bmp = New-Object System.Drawing.Bitmap($rect.Width, $rect.Height)
    $g = [System.Drawing.Graphics]::FromImage($bmp)
    try {
        $g.CopyFromScreen($rect.Left, $rect.Top, 0, 0, $rect.Size)
    } finally {
        $g.Dispose()
    }
    return $bmp
}

function Measure-HpBar([System.Drawing.Rectangle]$rect) {
    $bmp = Capture-Rect $rect
    try {
        $total = 0
        $alivePx = 0
        $redPx = 0
        $stepX = [Math]::Max(1, [int]($bmp.Width / 40))
        $stepY = [Math]::Max(1, [int]($bmp.Height / 6))
        for ($x = 0; $x -lt $bmp.Width; $x += $stepX) {
            for ($y = 0; $y -lt $bmp.Height; $y += $stepY) {
                $c = $bmp.GetPixel($x, $y)
                $total++
                # Green real HP or bright white/pale temp HP
                $isGreen = ($c.G -gt 105 -and ($c.G - $c.R) -gt 25 -and ($c.G - $c.B) -gt 15)
                $isTempWhite = ($c.R -gt 185 -and $c.G -gt 185 -and $c.B -gt 185)
                $isDownRed = ($c.R -gt 150 -and $c.G -lt 80 -and $c.B -lt 80)
                if ($isGreen -or $isTempWhite) { $alivePx++ }
                if ($isDownRed) { $redPx++ }
            }
        }
        $ratio = if ($total -gt 0) { [Math]::Round($alivePx / $total, 3) } else { 0.0 }
        $redRatio = if ($total -gt 0) { [Math]::Round($redPx / $total, 3) } else { 0.0 }
        return @{
            ratio = $ratio
            down = ($redRatio -gt 0.25 -or $ratio -lt 0.05)
        }
    } finally {
        $bmp.Dispose()
    }
}

function Get-VoteSignature([System.Drawing.Bitmap]$bmp) {
    # Dense scan around the horizontal center where the purple Twitch icon sits in the vote bar.
    $purple = 0
    $pTotal = 0
    $cx0 = [int](0.44 * $bmp.Width)
    $cx1 = [int](0.56 * $bmp.Width)
    $cy0 = [int](0.25 * $bmp.Height)
    $cy1 = [int](0.65 * $bmp.Height)
    for ($px = $cx0; $px -lt $cx1; $px += 2) {
        for ($py = $cy0; $py -lt $cy1; $py += 2) {
            $c = $bmp.GetPixel($px, $py)
            $pTotal++
            if ($c.B -gt 145 -and $c.R -gt 70 -and ($c.B - $c.G) -gt 40 -and ($c.R - $c.G) -gt 12) {
                $purple++
            }
        }
    }
    $samples = New-Object System.Collections.Generic.List[int]
    $cols = 32
    $rows = 16
    for ($ix = 0; $ix -lt $cols; $ix++) {
        $px = [int](($ix + 0.5) * $bmp.Width / $cols)
        for ($iy = 0; $iy -lt $rows; $iy++) {
            $py = [int](($iy + 0.5) * $bmp.Height / $rows)
            $c = $bmp.GetPixel($px, $py)
            $samples.Add([int](($c.R + $c.G + $c.B) / 3))
        }
    }
    return @{
        purple_ratio = if ($pTotal -gt 0) { $purple / $pTotal } else { 0.0 }
        luma = $samples.ToArray()
    }
}

function Get-MeanDiff($a, $b) {
    if ($null -eq $a -or $null -eq $b -or $a.Length -ne $b.Length) { return 999.0 }
    $sum = 0
    for ($i = 0; $i -lt $a.Length; $i++) {
        $sum += [Math]::Abs($a[$i] - $b[$i])
    }
    return $sum / $a.Length
}

function Bitmap-ToPngBase64([System.Drawing.Bitmap]$bmp) {
    $ms = New-Object System.IO.MemoryStream
    try {
        $bmp.Save($ms, [System.Drawing.Imaging.ImageFormat]::Png)
        return [Convert]::ToBase64String($ms.ToArray())
    } finally {
        $ms.Dispose()
    }
}

$voteRect = To-Rect $cfg.vote_region
$hpRects = @()
foreach ($b in $cfg.hp_bars) {
    $hpRects += (To-Rect $b)
}

if ($Calibrate) {
    Write-Host "将在 3 秒后截取当前主屏幕（请切回无边框窗口化的鼠疫2画面）..." -ForegroundColor Cyan
    Start-Sleep -Seconds 3
    $full = Capture-Rect $bounds
    $g = [System.Drawing.Graphics]::FromImage($full)
    $penVote = New-Object System.Drawing.Pen([System.Drawing.Color]::Magenta, 4)
    $penHp = New-Object System.Drawing.Pen([System.Drawing.Color]::Lime, 3)
    $g.DrawRectangle($penVote, $voteRect)
    foreach ($r in $hpRects) { $g.DrawRectangle($penHp, $r) }
    $penVote.Dispose()
    $penHp.Dispose()
    $g.Dispose()
    $fullPath = Join-Path $scriptDir 'calibrate_preview.png'
    $full.Save($fullPath, [System.Drawing.Imaging.ImageFormat]::Png)
    $full.Dispose()

    $vc = Capture-Rect $voteRect
    $vcPath = Join-Path $scriptDir 'vote_crop_preview.png'
    $vc.Save($vcPath, [System.Drawing.Imaging.ImageFormat]::Png)
    $vc.Dispose()

    Write-Host "[OK] 已生成校准预览：" -ForegroundColor Green
    Write-Host "     全屏框选图：$fullPath （洋红框=投票区，绿框=血条）"
    Write-Host "     投票区特写：$vcPath"
    Write-Host "     如有偏移，调整 client_config.json 里的百分比 x/y/w/h 后再跑 -Calibrate 确认即可。"
    exit 0
}

Write-Host "=== 哈基米导演抓屏端已启动 ===" -ForegroundColor Cyan
Write-Host "主屏分辨率: ${sw}x${sh} | 目标服务器: $endpoint"
Write-Host "游戏请使用【无边框窗口化】。按 Ctrl+C 停止。"

$prevLuma = $null
$lastHeartbeat = [DateTime]::MinValue
$purpleThresh = [double]$cfg.purple_ratio_threshold
$diffThresh = [double]$cfg.change_diff_threshold
$intervalMs = [int]$cfg.interval_ms
$heartbeatSec = [double]$cfg.heartbeat_sec

while ($true) {
    $swTick = [System.Diagnostics.Stopwatch]::StartNew()
    $voteBmp = $null
    try {
        $bars = @()
        foreach ($r in $hpRects) {
            $bars += Measure-HpBar $r
        }
        $hpStats = @{ bars = $bars }

        $voteBmp = Capture-Rect $voteRect
        $sig = Get-VoteSignature $voteBmp
        $diff = Get-MeanDiff $prevLuma $sig.luma
        $prevLuma = $sig.luma

        $shouldSendImg = $ForceSend -or ($sig.purple_ratio -ge $purpleThresh) -or ($diff -ge $diffThresh)
        $now = [DateTime]::UtcNow

        if ($shouldSendImg) {
            $payload = @{
                image_b64 = Bitmap-ToPngBase64 $voteBmp
                ext = '.png'
                hp_stats = $hpStats
                purple_ratio = [Math]::Round($sig.purple_ratio, 4)
            } | ConvertTo-Json -Compress -Depth 5
            $resp = Invoke-RestMethod -Uri $endpoint -Method Post -ContentType 'application/json; charset=utf-8' -Body ([System.Text.Encoding]::UTF8.GetBytes($payload)) -TimeoutSec 6
            if ($resp.acted) {
                Write-Host "[$(Get-Date -Format 'HH:mm:ss')] 导演已出手: $($resp.decision.choice) | $($resp.decision.comment)" -ForegroundColor Magenta
            } else {
                Write-Host "[$(Get-Date -Format 'HH:mm:ss')] 已送检 (紫像素=$([Math]::Round($sig.purple_ratio,3)), diff=$([Math]::Round($diff,1))): $($resp.reason)" -ForegroundColor DarkGray
            }
            $lastHeartbeat = $now
        } elseif (($now - $lastHeartbeat).TotalSeconds -ge $heartbeatSec) {
            $payload = @{ hp_stats = $hpStats } | ConvertTo-Json -Compress -Depth 5
            Invoke-RestMethod -Uri $endpoint -Method Post -ContentType 'application/json; charset=utf-8' -Body ([System.Text.Encoding]::UTF8.GetBytes($payload)) -TimeoutSec 3 | Out-Null
            $lastHeartbeat = $now
        }
    } catch {
        Write-Host "[$(Get-Date -Format 'HH:mm:ss')] 上报失败: $($_.Exception.Message)" -ForegroundColor Yellow
    } finally {
        if ($null -ne $voteBmp) { $voteBmp.Dispose() }
    }

    $sleepMs = [Math]::Max(150, $intervalMs - [int]$swTick.ElapsedMilliseconds)
    Start-Sleep -Milliseconds $sleepMs
}
