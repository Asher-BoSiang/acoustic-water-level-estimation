param(
    [string]$Destination = (Join-Path $PSScriptRoot 'tablet-trials'),
    [string]$Serial = ''
)
$ErrorActionPreference = 'Stop'
$adb = Join-Path $env:LOCALAPPDATA 'Android/Sdk/platform-tools/adb.exe'
if (-not (Test-Path -LiteralPath $adb)) { throw 'ADB not found. Install Android SDK Platform-Tools first.' }
$deviceArgs = @()
if ($Serial) { $deviceArgs = @('-s', $Serial) }
New-Item -ItemType Directory -Force -Path $Destination | Out-Null
& $adb @deviceArgs pull '/sdcard/Android/data/org.waterlevel/files/trials/.' $Destination
if ($LASTEXITCODE -ne 0) { throw 'Pull failed. Unlock the tablet, enable USB debugging, and accept the computer prompt.' }
Write-Output "Trial WAV, CSV, and metadata saved to $Destination"
