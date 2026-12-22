param(
    [ValidateSet("zh", "en", "ru", "de", "fr", "es", "pt", "it", "jp", "ko", "tr")]
    [string]$Lang = "zh",
    [string]$AndroidSdk = "D:\Android\Sdk",
    [switch]$ClearEarthCache,
    [switch]$ClearOfflineQueue
)

$ErrorActionPreference = "Stop"

$repoRoot = Split-Path -Parent $PSScriptRoot
$dataDir = Join-Path $repoRoot "rebuild\local_service\data"
$staticRoot = Join-Path $dataDir "rev83782-test-static-root"
$adb = Join-Path $AndroidSdk "platform-tools\adb.exe"
$remoteDir = "/sdcard/Android/data/com.socialquantum.acity"
$remoteCache = "/storage/emulated/0/Android/data/com.socialquantum.acity/cache"

if (-not (Test-Path $adb)) { throw "adb.exe not found at $adb" }
if (-not (Test-Path $staticRoot)) { throw "Static root not found at $staticRoot" }

$LangMap = @{
    ru = 1; en = 2; de = 3; ko = 4; fr = 5; zh = 6; es = 8; jp = 9; pt = 10; it = 11; tr = 12
}
$langCode = $LangMap[$Lang]

Write-Output "Force-stopping com.socialquantum.acity before seeding..."
& $adb shell am force-stop com.socialquantum.acity | Out-Null
& $adb shell mkdir -p $remoteDir | Out-Null

# Core .108 static objects (using 4.07-adapted city_items_2, city_hierarchy & city_earth, and PNG-only textures_2)
$coreFiles = @(
    @{ Src = "city_allow_building_map.yml"; Dst = "city_allow_building_map.yml.108" },
    @{ Src = "city_earth_407.dat"; Dst = "city_earth.dat.108" },
    @{ Src = "city_hierarchy_407.yml"; Dst = "city_hierarchy.yml.108" },
    @{ Src = "city_items_2_407.bin"; Dst = "city_items_2.bin.108" },
    @{ Src = "city_options_407.yml"; Dst = "city_options.yml.108" },
    @{ Src = "city_quests_407.yml"; Dst = "city_quests.yml.108" },
    @{ Src = "city_requests.yml"; Dst = "city_requests.yml.108" },
    @{ Src = "city_stat.yml"; Dst = "city_stat.yml.108" },
    @{ Src = "city_tutorial.yml"; Dst = "city_tutorial.yml.108" },
    @{ Src = "og_actions.yml"; Dst = "og_actions.yml.108" },
    @{ Src = "iCity\textures_2_png.plist"; Dst = "textures_2.plist.108" },
    @{ Src = "iCity\ui\object_images.city@2x.zip"; Dst = "object_images.city@2x.zip.108" },
    @{ Src = "iCity\ui\update_city\client_images_update\client_images_update.city32@2x.zip"; Dst = "client_images_update.city32@2x.zip.108" },
    @{ Src = "iCity\ui\font_zh.zip"; Dst = "font_zh.zip" }
)

foreach ($item in $coreFiles) {
    $srcPath = Join-Path $staticRoot $item.Src
    if (-not (Test-Path $srcPath)) {
        throw "Missing required seed asset: $srcPath"
    }
    Write-Output "Pushing $($item.Dst) ..."
    & $adb push $srcPath "$remoteDir/$($item.Dst)" | Out-Null
}

# Localization .108 strings (zh / en / ru)
$locDir = Join-Path $staticRoot "iCity\localization"
foreach ($locLang in @("zh", "en", "ru")) {
    foreach ($prefix in @("client_text.city", "client_text.common", "code", "items.city", "quests.city", "tutorial.city")) {
        $srcPath = Join-Path $locDir "$prefix.$locLang.strings"
        if (Test-Path $srcPath) {
            & $adb push $srcPath "$remoteDir/$prefix.$locLang.strings.108" | Out-Null
        }
    }
}

if ($ClearEarthCache) {
    Write-Output "Clearing cached earth_0 tiles on emulator..."
    & $adb shell "find $remoteCache -name '*earth_0*' -delete 2>/dev/null" | Out-Null
}

if ($ClearOfflineQueue) {
    Write-Output "Clearing client offline request queue files..."
    & $adb shell "rm -f $remoteDir/social_quantum_*_requests.xml*" | Out-Null
}

# Update preferences.txt idempotently
$tmpPref = Join-Path $env:TEMP "megapolis_seed_preferences.txt"
Remove-Item $tmpPref -ErrorAction SilentlyContinue
$prevEap = $ErrorActionPreference
$ErrorActionPreference = "Continue"
& $adb pull "$remoteDir/preferences.txt" $tmpPref 2>$null | Out-Null
$ErrorActionPreference = $prevEap
$lines = @()
if (Test-Path $tmpPref) {
    $lines = Get-Content -Path $tmpPref -Encoding UTF8
}

$desired = [ordered]@{
    "StaticObjects_PrevVersion" = "108"
    "StaticObjects_UseRandom" = "false"
    "StaticObjects_Version" = "108"
    "language_available_art" = "1 2 3 4 5 6 8 9 10 11 12 "
    "language_available_text" = "1 2 3 4 5 6 8 9 10 11 12 "
    "language_selected_language" = "$langCode"
}

$map = @{}
foreach ($l in $lines) {
    if ($l -match '^([^=]+)=(.*)$') {
        $map[$Matches[1]] = $Matches[2]
    }
}
foreach ($k in $desired.Keys) {
    $map[$k] = $desired[$k]
}
$outLines = ($map.Keys | Sort-Object | ForEach-Object { "$_=$($map[$_])" })
[System.IO.File]::WriteAllText($tmpPref, (($outLines -join "`n") + "`n"), (New-Object System.Text.UTF8Encoding($false)))
& $adb push $tmpPref "$remoteDir/preferences.txt" | Out-Null
Remove-Item $tmpPref -ErrorAction SilentlyContinue

if ($Lang -eq "zh") {
    $pinyinIme = "com.google.android.inputmethod.pinyin/.PinyinIME"
    $prevEap = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    $allImes = (& $adb shell "ime list -a -s" 2>$null | Out-String)
    if ($allImes -match [regex]::Escape($pinyinIme)) {
        & $adb shell "pm grant com.google.android.inputmethod.pinyin android.permission.READ_CONTACTS" 2>$null | Out-Null
        & $adb shell "ime enable $pinyinIme" 2>$null | Out-Null
        & $adb shell "ime set $pinyinIme" 2>$null | Out-Null
    }
    & $adb shell "settings put secure show_ime_with_hard_keyboard 1" 2>$null | Out-Null
    $ErrorActionPreference = $prevEap
}

Write-Output "Device seeded cleanly (StaticObjects_Version=108, language=$Lang [$langCode])."
