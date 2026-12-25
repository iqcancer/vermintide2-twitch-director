# Local build only. No Steam upload, workshop writes, overwrites or cleanup.
param([string]$SdkRoot)
$ErrorActionPreference = 'Stop'
$compiler = 'sdk\engine\win64\dev\stingray_win64_dev_x64.exe'
function Find-VermintideSdk {
    $steam = Get-ItemPropertyValue -LiteralPath 'HKCU:\Software\Valve\Steam' -Name SteamPath -ErrorAction SilentlyContinue
    $libraries = @($steam, "${env:ProgramFiles(x86)}\Steam") | Where-Object { $_ }
    foreach ($root in $libraries) {
        $vdf = Join-Path $root 'steamapps\libraryfolders.vdf'
        if (Test-Path -LiteralPath $vdf -PathType Leaf) {
            foreach ($line in Get-Content -LiteralPath $vdf -Encoding UTF8) {
                if ($line -match '^\s*"path"\s*"([^"]+)"') { $libraries = @($libraries) + $Matches[1].Replace('\\','\') }
            }
        }
    }
    foreach ($root in ($libraries | Select-Object -Unique)) {
        $apps = Join-Path $root 'steamapps'
        $manifest = Join-Path $apps 'appmanifest_866060.acf'
        $names = @('Vermintide 2 Modding Tools', 'Warhammer Vermintide 2 SDK')
        if (Test-Path -LiteralPath $manifest -PathType Leaf) {
            if ((Get-Content -LiteralPath $manifest -Raw -Encoding UTF8) -match '"installdir"\s*"([^"\\/]+)"') {
                $names += $Matches[1]
            }
        }
        foreach ($name in $names) {
            $candidate = Join-Path $apps "common\$name"
            if (Test-Path -LiteralPath (Join-Path $candidate $compiler) -PathType Leaf) { return $candidate }
        }
    }
}
if (-not $SdkRoot) { $SdkRoot = Find-VermintideSdk }
if (-not $SdkRoot) { throw 'Install Steam SDK 866060 or pass -SdkRoot <SDK folder>.' }
$exe = (Get-Item -LiteralPath (Join-Path $SdkRoot $compiler)).FullName
$core = (Get-Item -LiteralPath (Join-Path $SdkRoot 'sdk')).FullName
$out = Join-Path $PSScriptRoot 'bundleV2'
if (Test-Path -LiteralPath $out) { throw 'bundleV2 exists. Move it aside before building.' }
$temp = New-Item -ItemType Directory -Path (Join-Path $env:TEMP ("mutitwitch-build-" + [guid]::NewGuid()))
$source = New-Item -ItemType Directory -Path (Join-Path $temp.FullName 'source')
$data = Join-Path $temp.FullName 'compile'
$bundle = Join-Path $temp.FullName 'bundle'
foreach ($file in 'mutitwitch.mod','bundle_stripping.sjson','resource_packages','scripts') {
    Copy-Item -LiteralPath (Join-Path $PSScriptRoot $file) -Destination $source.FullName -Recurse
}
Write-Output "Build files and logs: $temp"
Push-Location -LiteralPath (Split-Path -Parent $exe)
try {
    & $exe --compile-for win32 --source-dir $source.FullName --data-dir $data --bundle-dir $bundle --map-source-dir core $core
    if ($LASTEXITCODE -ne 0) { throw "Stingray returned $LASTEXITCODE" }
} finally { Pop-Location }
$files = Get-ChildItem -LiteralPath $bundle -File | Where-Object { $_.Name -match '^[0-9a-f]+(\.stream)?$' }
if (-not ($files | Where-Object { !$_.Extension -and $_.Length })) { throw 'Stingray produced no bundle.' }
New-Item -ItemType Directory -Path $out | Out-Null
foreach ($file in $files) {
    $name = $file.Name
    if (!$file.Extension) { $name += '.mod_bundle' }
    Copy-Item -LiteralPath $file.FullName -Destination (Join-Path $out $name)
}
Copy-Item -LiteralPath (Join-Path $source.FullName 'mutitwitch.mod') -Destination $out
Write-Output "Local build: $out"
