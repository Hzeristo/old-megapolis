param(
    [int]$Port = 8765,
    [string]$AndroidSdk = "D:\Android\Sdk",
    [switch]$KeepEmulator,
    [switch]$KeepGateway
)

$ErrorActionPreference = "Continue"
$adb = Join-Path $AndroidSdk "platform-tools\adb.exe"

# 0. Stop any open Megapolis scrcpy desktop shell windows
$scrcpyProcs = Get-CimInstance Win32_Process -Filter "Name = 'scrcpy.exe'" -ErrorAction SilentlyContinue |
    Where-Object { $_.CommandLine -and $_.CommandLine -match 'Megapolis' }
foreach ($sp in $scrcpyProcs) {
    Write-Output "Stopping scrcpy process PID=$($sp.ProcessId) ..."
    Stop-Process -Id $sp.ProcessId -Force -ErrorAction SilentlyContinue
}

# 1. Stop game (and optionally emulator)
if (Test-Path $adb) {
    $devicesOut = & $adb devices 2>$null
    $hasDevice = ($devicesOut | Select-String -Pattern "`tdevice$").Count -gt 0
    if ($hasDevice) {
        Write-Output "Force-stopping com.socialquantum.acity ..."
        & $adb shell am force-stop com.socialquantum.acity 2>$null | Out-Null
        if (-not $KeepEmulator) {
            Write-Output "Shutting down Android emulator gracefully (adb emu kill)..."
            & $adb emu kill 2>$null | Out-Null
        }
    } else {
        Write-Output "No running ADB device detected."
    }
}

# 2. Stop local gateway process
if (-not $KeepGateway) {
    $killed = 0
    $procs = Get-CimInstance Win32_Process -Filter "Name LIKE 'python%'" -ErrorAction SilentlyContinue |
        Where-Object { $_.CommandLine -and $_.CommandLine -match 'megapolis_local_service\.gateway' -and $_.CommandLine -match "--port\s+$Port\b" }
    foreach ($p in $procs) {
        Write-Output "Stopping gateway process PID=$($p.ProcessId) ..."
        Stop-Process -Id $p.ProcessId -Force -ErrorAction SilentlyContinue
        $killed++
    }
    if ($killed -eq 0) {
        Write-Output "No megapolis_local_service.gateway process found on port $Port."
    }
}

Write-Output "Stop complete."
