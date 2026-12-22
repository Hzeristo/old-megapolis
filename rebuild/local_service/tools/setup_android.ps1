param(
    [string]$AndroidRoot = "D:\Android",
    [string]$AvdName = "Megapolis_X86_API28",
    [switch]$Start
)

$ErrorActionPreference = "Stop"
$sdkRoot = Join-Path $AndroidRoot "Sdk"
$avdRoot = Join-Path $AndroidRoot "Avd"
$sdkManager = Get-ChildItem $sdkRoot -Recurse -Filter "sdkmanager.bat" -File -ErrorAction SilentlyContinue | Select-Object -First 1
$avdManager = Get-ChildItem $sdkRoot -Recurse -Filter "avdmanager.bat" -File -ErrorAction SilentlyContinue | Select-Object -First 1
$emulator = Get-ChildItem $sdkRoot -Recurse -Filter "emulator.exe" -File -ErrorAction SilentlyContinue | Select-Object -First 1

if(-not $sdkManager -or -not $avdManager -or -not $emulator) {
    throw "Android Studio must be opened once and configured with SDK location $sdkRoot before running this script."
}

New-Item -ItemType Directory -Force -Path $avdRoot | Out-Null
[Environment]::SetEnvironmentVariable("ANDROID_HOME", $sdkRoot, "User")
[Environment]::SetEnvironmentVariable("ANDROID_SDK_ROOT", $sdkRoot, "User")
[Environment]::SetEnvironmentVariable("ANDROID_AVD_HOME", $avdRoot, "User")
$env:ANDROID_HOME = $sdkRoot
$env:ANDROID_SDK_ROOT = $sdkRoot
$env:ANDROID_AVD_HOME = $avdRoot

$packages = @(
    "platform-tools",
    "emulator",
    "platforms;android-28",
    "system-images;android-28;google_apis;x86"
)
& $sdkManager.FullName "--sdk_root=$sdkRoot" $packages
if($LASTEXITCODE -ne 0) { throw "sdkmanager failed with exit code $LASTEXITCODE" }

$licenseInput = ((1..30 | ForEach-Object { "y" }) -join "`n") + "`n"
$licenseInput | & $sdkManager.FullName "--sdk_root=$sdkRoot" "--licenses" | Out-Host

$existing = & $avdManager.FullName "list" "avd" | Select-String -SimpleMatch "Name: $AvdName"
if(-not $existing) {
    "no" | & $avdManager.FullName "create" "avd" "-n" $AvdName "-k" "system-images;android-28;google_apis;x86" "--device" "pixel_2" "--force"
    if($LASTEXITCODE -ne 0) { throw "avdmanager failed with exit code $LASTEXITCODE" }
}

# Ensure AVD has 4 GB RAM + host GPU enabled (prevents OOM under 4.07 static load + scrcpy VirtualDisplay)
$avdConfig = Join-Path $avdRoot "$AvdName.avd\config.ini"
if (Test-Path $avdConfig) {
    $cfgTxt = Get-Content -Path $avdConfig -Raw
    foreach ($kv in @(
        @("hw.ramSize", "4G"),
        @("vm.heapSize", "512M"),
        @("hw.gpu.enabled", "yes"),
        @("hw.gpu.mode", "host"),
        @("hw.keyboard", "yes")
    )) {
        $k, $v = $kv[0], $kv[1]
        $pat = "(?m)^" + [regex]::Escape($k) + "=.*$"
        if ($cfgTxt -match $pat) {
            $cfgTxt = [regex]::Replace($cfgTxt, $pat, "$k=$v")
        } else {
            $cfgTxt = $cfgTxt.TrimEnd("`r", "`n") + "`r`n$k=$v`r`n"
        }
    }
    [System.IO.File]::WriteAllText($avdConfig, $cfgTxt, (New-Object System.Text.UTF8Encoding($false)))
}

& $sdkRoot\platform-tools\adb.exe start-server
& $emulator.FullName "-list-avds"
if($Start) {
    Start-Process -FilePath $emulator.FullName -ArgumentList @("-avd", $AvdName, "-memory", "4096", "-no-snapshot", "-gpu", "host") -WindowStyle Hidden
}
