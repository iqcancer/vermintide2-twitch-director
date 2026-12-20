$ErrorActionPreference='Stop'
Set-Location -LiteralPath $PSScriptRoot
$env:DOTNET_CLI_TELEMETRY_OPTOUT='1'
$env:DOTNET_GENERATE_ASPNET_CERTIFICATE='false'
$python = Join-Path $PSScriptRoot '.venv-server\Scripts\python.exe'
function Invoke-CheckedBuild {
    param ([string]$Tool,[string[]]$Arguments)
    & $Tool @Arguments
    if ($LASTEXITCODE -ne 0) {throw "$Tool failed with $LASTEXITCODE"}
}
$restore=@('restore','client','--packages','.\build\cache')
if(Test-Path -LiteralPath '.\build\packages\microsoft.windowsdesktop.app.runtime.win-x64.10.0.16.nupkg'){
    $restore+=@('--source','build\packages','-p:NuGetAudit=false')
}
Invoke-CheckedBuild dotnet $restore
Invoke-CheckedBuild dotnet @('publish','client','-c','Release','--no-restore','-o','dist')
Invoke-CheckedBuild $python @('-m','PyInstaller','--clean','--noconfirm','--windowed','--onefile','--name','DirectorServer','--specpath','build','--workpath','build\py','--distpath','dist','--add-data',"$PWD\server\index.html:.",'--add-data',"$PWD\server\app.css:.",'--add-data',"$PWD\server\app.js:.",'--paths',"$PWD\server",'server\main.pyw')
Invoke-CheckedBuild $python @('-X','utf8','-B','tests\test_v2.py')
Invoke-CheckedBuild $python @('-X','utf8','-B','tests\test_web.py')
Get-FileHash -Algorithm SHA256 -Path .\dist\*.exe
