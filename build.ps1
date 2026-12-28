# Builds ScreenSleepTray.exe with the C# compiler that ships with Windows (.NET Framework 4.x).
param([string]$Out = (Join-Path $PSScriptRoot 'ScreenSleepTray.exe'), [string]$Platform = 'anycpu')
$ErrorActionPreference = 'Stop'
$src = Join-Path $PSScriptRoot 'src'
$csc = 'Framework64', 'Framework' |
    ForEach-Object { Join-Path $env:WINDIR "Microsoft.NET\$_\v4.0.30319\csc.exe" } |
    Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $csc) { throw '.NET Framework 4.x is not installed.' }
& $csc /nologo /target:winexe "/platform:$Platform" /optimize+ /codepage:65001 /warn:4 `
    "/out:$Out" "/win32icon:$src\app.ico" "/win32manifest:$src\app.manifest" `
    "/resource:$src\app.ico,app.ico" "/resource:$PSScriptRoot\mac-linux\strings.json,strings.json" `
    /r:System.dll /r:System.Drawing.dll /r:System.Windows.Forms.dll /r:System.Web.Extensions.dll `
    "$src\Program.cs" "$src\PowerSettings.cs" "$src\McpServer.cs" "$src\Lang.cs" "$src\SystemUsage.cs" "$src\Overlay.cs"
if ($LASTEXITCODE -ne 0) { throw "Build failed ($LASTEXITCODE). If the exe is running, exit it from the tray first." }
Write-Host "Built $Out"
