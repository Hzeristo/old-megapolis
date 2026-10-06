param(
    [string]$AndroidRoot = "D:\Android",
    [string]$AvdName = "megapolis_api28",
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
    "system-images;android-28;google_apis;x86_64"
)
& $sdkManager.FullName "--sdk_root=$sdkRoot" $packages
if($LASTEXITCODE -ne 0) { throw "sdkmanager failed with exit code $LASTEXITCODE" }

$licenseInput = ((1..30 | ForEach-Object { "y" }) -join "`n") + "`n"
$licenseInput | & $sdkManager.FullName "--sdk_root=$sdkRoot" "--licenses" | Out-Host

$existing = & $avdManager.FullName "list" "avd" | Select-String -SimpleMatch "Name: $AvdName"
if(-not $existing) {
    "no" | & $avdManager.FullName "create" "avd" "-n" $AvdName "-k" "system-images;android-28;google_apis;x86_64" "--device" "pixel_2" "--force"
    if($LASTEXITCODE -ne 0) { throw "avdmanager failed with exit code $LASTEXITCODE" }
}

& $sdkRoot\platform-tools\adb.exe start-server
& $emulator.FullName "-list-avds"
if($Start) {
    Start-Process -FilePath $emulator.FullName -ArgumentList @("-avd", $AvdName, "-no-snapshot", "-gpu", "swiftshader_indirect") -WindowStyle Hidden
}
