param(
    [string]$AvdName = "Megapolis_X86_API28",
    [ValidateSet("swiftshader_indirect", "host", "auto")]
    [string]$Gpu = "swiftshader_indirect",
    [int]$Port = 8765,
    [string]$DbPath = "",
    [string]$AndroidSdk = "D:\Android\Sdk",
    [ValidateSet("", "zh", "en", "ru", "de", "fr", "es", "pt", "it", "jp", "ko", "tr")]
    [string]$Lang = "",
    [switch]$OnlineCdn,
    [switch]$Headless,
    [switch]$ColdBoot,
    [switch]$SkipLaunchApp
)

$ErrorActionPreference = "Stop"

$adb = Join-Path $AndroidSdk "platform-tools\adb.exe"
$emulator = Join-Path $AndroidSdk "emulator\emulator.exe"
$startGateway = Join-Path $PSScriptRoot "start_gateway.ps1"
$switchLang = Join-Path $PSScriptRoot "switch_language.ps1"

if (-not (Test-Path $adb)) { throw "adb.exe not found at $adb" }
if (-not (Test-Path $emulator)) { throw "emulator.exe not found at $emulator" }

# 1. Start local gateway (pure-offline by default)
$gwParams = @{ Port = $Port; Background = $true }
if ($DbPath) { $gwParams["DbPath"] = $DbPath }
if ($OnlineCdn) { $gwParams["OnlineCdn"] = $true }
& $startGateway @gwParams

# 2. Ensure Android emulator is running and booted
& $adb start-server | Out-Null
$devicesOut = & $adb devices
$hasDevice = ($devicesOut | Select-String -Pattern "`tdevice$").Count -gt 0

if (-not $hasDevice) {
    $emuArgs = @("-avd", $AvdName, "-gpu", $Gpu, "-no-audio")
    if ($ColdBoot) { $emuArgs += "-no-snapshot-load" }
    if ($Headless) { $emuArgs += "-no-window" }
    Write-Output "Launching AVD '$AvdName' (gpu=$Gpu, headless=$Headless, coldBoot=$ColdBoot)..."
    Start-Process -FilePath $emulator -ArgumentList $emuArgs | Out-Null

    Write-Output "Waiting for ADB device and Android boot completion..."
    & $adb wait-for-device | Out-Null
    $booted = $false
    for ($i = 0; $i -lt 90; $i++) {
        $prop = (& $adb shell getprop sys.boot_completed 2>$null | Out-String).Trim()
        if ($prop -eq "1") {
            $booted = $true
            break
        }
        Start-Sleep -Seconds 2
    }
    if (-not $booted) {
        throw "Emulator failed to finish booting within 180s."
    }
    Write-Output "Emulator booted."
} else {
    Write-Output "Reusing running Android emulator."
}

# 3. Forward localhost port to host gateway
& $adb reverse "tcp:$Port" "tcp:$Port" | Out-Null
Write-Output "Configured adb reverse tcp:$Port -> tcp:$Port"

# 4. Optional language switch (restarts app automatically)
if ($Lang) {
    & $switchLang -Lang $Lang -AdbPath $adb -Port $Port
    exit 0
}

# 5. Launch Megapolis 4.07 APK
if (-not $SkipLaunchApp) {
    Write-Output "Launching com.socialquantum.acity ..."
    & $adb shell monkey -p com.socialquantum.acity -c android.intent.category.LAUNCHER 1 | Out-Null
    Write-Output "Megapolis 4.07 launched."
}
