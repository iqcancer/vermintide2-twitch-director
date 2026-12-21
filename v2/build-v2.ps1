param([switch]$ServerOnly)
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
if(-not $ServerOnly){
    Invoke-CheckedBuild dotnet $restore
    Invoke-CheckedBuild dotnet @('publish','client','-c','Release','--no-restore','-o','dist')
}
Invoke-CheckedBuild $python @('-m','PyInstaller','--clean','--noconfirm','--workpath','build\py','--distpath','dist','DirectorServer.spec')
$tests=@('-X','utf8','-B','tests\test_v2.py')
if($ServerOnly){$tests+=@('Tests','PendingTests','Packages.test_server_exe')}
Invoke-CheckedBuild $python $tests
Invoke-CheckedBuild $python @('-X','utf8','-B','tests\test_web.py')
Get-FileHash -Algorithm SHA256 -Path .\dist\*.exe
