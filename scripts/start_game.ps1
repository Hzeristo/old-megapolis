param(
    [string]$AvdName = "Megapolis_X86_API28",
    [ValidateSet("host", "swiftshader_indirect", "auto")]
    [string]$Gpu = "host",
    [int]$MemoryMB = 4096,
    [int]$SurfaceFlingerMaxMB = 300,
    [int]$Port = 8765,
    [string]$DbPath = "",
    [string]$AndroidSdk = "D:\Android\Sdk",
    [ValidateSet("", "zh", "en", "ru", "de", "fr", "es", "pt", "it", "jp", "ko", "tr")]
    [string]$Lang = "",
    [switch]$Desktop,
    [string]$ScrcpyPath = "",
    [ValidateRange(0, 8192)]
    [int]$WindowWidth = 2240,
    [switch]$Fullscreen,
    [switch]$Borderless,
    [switch]$Mute,
    [switch]$KeepRunningOnExit,
    [switch]$OnlineCdn,
    [switch]$Headless,
    [switch]$ColdBoot,
    [switch]$UseQuickBoot,
    [switch]$ReinstallApk,
    [switch]$SkipLaunchApp,
    [ValidateRange(0, 8192)]
    [int]$VideoMaxSize = 0,
    [string]$VideoBitRate = "",
    [ValidateSet("uhid", "sdk")]
    [string]$KeyboardMode = "uhid",
    [string]$NativeSkin = "2560x1440",
    [ValidateRange(0, 1000)]
    [int]$NativeDpi = 480,
    [ValidateRange(1, 16)]
    [int]$Cores = 6,
    [switch]$WaitForExit
)

$ErrorActionPreference = "Stop"

# The desktop batch file launches Windows PowerShell, even from a PowerShell 7 session.
if (-not (Get-Command Get-FileHash -ErrorAction SilentlyContinue)) {
    Import-Module (Join-Path $PSHOME "Modules\Microsoft.PowerShell.Utility\Microsoft.PowerShell.Utility.psd1")
}

$adb = Join-Path $AndroidSdk "platform-tools\adb.exe"
$emulator = Join-Path $AndroidSdk "emulator\emulator.exe"
$startGateway = Join-Path $PSScriptRoot "start_gateway.ps1"
$stopGame = Join-Path $PSScriptRoot "stop_game.ps1"
$switchLang = Join-Path $PSScriptRoot "switch_language.ps1"

if (-not (Test-Path $adb)) { throw "adb.exe not found at $adb" }
if (-not (Test-Path $emulator)) { throw "emulator.exe not found at $emulator" }

function Resolve-ScrcpyPath {
    param([string]$ExplicitPath)
    if ($ExplicitPath) {
        if (Test-Path $ExplicitPath) { return (Resolve-Path $ExplicitPath).Path }
        throw "scrcpy.exe not found at explicit path: $ExplicitPath"
    }
    $cmd = Get-Command scrcpy -ErrorAction SilentlyContinue
    if ($cmd -and (Test-Path $cmd.Source)) { return $cmd.Source }

    $candidates = @(
        (Join-Path $env:LOCALAPPDATA "Microsoft\WinGet\Links\scrcpy.exe")
    )
    $wingetPkgs = Join-Path $env:LOCALAPPDATA "Microsoft\WinGet\Packages"
    if (Test-Path $wingetPkgs) {
        $found = Get-ChildItem -Path $wingetPkgs -Filter "scrcpy.exe" -Recurse -ErrorAction SilentlyContinue | Select-Object -First 1
        if ($found) { $candidates += $found.FullName }
    }
    foreach ($cand in $candidates) {
        if ($cand -and (Test-Path $cand)) { return $cand }
    }
    throw "scrcpy.exe not found. Install via: winget install --id Genymobile.scrcpy"
}

$resolvedScrcpy = ""
if ($Desktop) {
    $resolvedScrcpy = Resolve-ScrcpyPath -ExplicitPath $ScrcpyPath
    $Headless = $true
}

# 1. Start local gateway (pure-offline by default)
$gwParams = @{ Port = $Port; Background = $true }
if ($DbPath) { $gwParams["DbPath"] = $DbPath }
if ($OnlineCdn) { $gwParams["OnlineCdn"] = $true }
& $startGateway @gwParams

# 2. Ensure Android emulator is running and booted
if (-not $env:ANDROID_AVD_HOME) {
    $defaultAvdHome = Join-Path (Split-Path -Parent $AndroidSdk) "Avd"
    if (Test-Path $defaultAvdHome) { $env:ANDROID_AVD_HOME = $defaultAvdHome }
}

function Start-MegapolisEmulator {
    param([bool]$DisableSnapshot)
    $useNativeWindow = (-not [bool]$Headless) -and (-not [bool]$Desktop)
    $disableAudio = [bool]$Mute -or ([bool]$Headless -and (-not [bool]$Desktop))
    $emuArgs = @("-avd", $AvdName, "-gpu", $Gpu, "-memory", "$MemoryMB", "-cores", "$Cores")
    if ($disableAudio) { $emuArgs += "-no-audio" }
    # Default to -no-snapshot on Android 9 x86 + gfxstream=1: QuickBoot snapshot
    # restore corrupts host FramebufferTarget (black screen), jumps the guest clock
    # (triggering OMX.google.h264.encoder SoftAVC ubsan: mul-overflow -> scrcpy
    # IllegalStateException), and accumulates SurfaceFlinger VirtualDisplay leaks.
    # /sdcard and /data still persist directly to userdata-qemu.img.qcow2.
    if ($DisableSnapshot) { $emuArgs += "-no-snapshot" }
    if ($Headless) {
        $emuArgs += "-no-window"
    } elseif ($useNativeWindow) {
        $emuArgs += "-no-boot-anim"
        if ($NativeSkin) {
            $emuArgs += @("-skin", $NativeSkin)
        }
        if ($NativeDpi -gt 0) {
            # Keep screenInches < 6.5" at 2560x1440 (5.86" @ 480 dpi) so 4.07 stays on
            # INTERFACE_PARADIGM_HIRES (full native 2560x1440 GL canvas + verified @2x bundles)
            # without requesting missing *_ipad@2x.zip tablet archives.
            $emuArgs += @("-dpi-device", "$NativeDpi", "-prop", "qemu.sf.lcd_density=$NativeDpi")
        }
    }
    $skinLabel = if ($useNativeWindow -and $NativeSkin) { "$NativeSkin@${NativeDpi}dpi" } else { "avd-default" }
    Write-Output "Launching AVD '$AvdName' (gpu=$Gpu, cores=$Cores, memory=${MemoryMB}MB, display=$skinLabel, headless=$Headless, audio=$(-not $disableAudio), noSnapshot=$DisableSnapshot)..."
    Start-Process -FilePath $emulator -ArgumentList $emuArgs -WindowStyle Hidden | Out-Null

    Write-Output "Waiting for ADB device and Android boot completion..."
    $prevEapLocal = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    & $adb wait-for-device 2>&1 | Out-Null
    $booted = $false
    for ($i = 0; $i -lt 90; $i++) {
        $prop = (& $adb shell getprop sys.boot_completed 2>$null | Out-String).Trim()
        if ($prop -eq "1") {
            $booted = $true
            break
        }
        Start-Sleep -Seconds 2
    }
    $ErrorActionPreference = $prevEapLocal
    if (-not $booted) {
        throw "Emulator failed to finish booting within 180s."
    }
    Write-Output "Emulator booted."
}

function Get-EmulatorHealth {
    param([string]$DeviceSerial)
    $sfMB = -1
    $totalMB = -1
    $freeMB = -1
    $prevEapLocal = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    $sfOut = (& $adb -s $DeviceSerial shell "dumpsys meminfo surfaceflinger 2>/dev/null" 2>$null | Out-String)
    if ($sfOut -match '(?m)^\s*TOTAL:\s+(\d+)') {
        $sfMB = [int][math]::Round(([double]$Matches[1]) / 1024.0)
    }
    $freeOut = (& $adb -s $DeviceSerial shell "free -m 2>/dev/null" 2>$null | Out-String)
    if ($freeOut -match '(?m)^Mem:\s+(\d+)\s+(\d+)\s+(\d+)') {
        $totalMB = [int]$Matches[1]
        $freeMB = [int]$Matches[3]
    }
    $ErrorActionPreference = $prevEapLocal
    return @{ SurfaceFlingerMB = $sfMB; TotalMB = $totalMB; FreeMB = $freeMB }
}

$prevEap = $ErrorActionPreference
$ErrorActionPreference = "Continue"
& $adb start-server 2>&1 | Out-Null
$devicesOut = & $adb devices 2>&1
$ErrorActionPreference = $prevEap
$deviceLines = @($devicesOut | Select-String -Pattern "^(\S+)\s+device$")
$hasDevice = $deviceLines.Count -gt 0
$launchedEmulator = $false

$disableSnapshot = (-not $UseQuickBoot) -or [bool]$ColdBoot

if (-not $hasDevice) {
    Start-MegapolisEmulator -DisableSnapshot $disableSnapshot
    $launchedEmulator = $true
    $prevEap = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    $devicesOut = & $adb devices 2>&1
    $ErrorActionPreference = $prevEap
    $deviceLines = @($devicesOut | Select-String -Pattern "^(\S+)\s+device$")
} else {
    Write-Output "Reusing running Android emulator."
}

$serial = if ($deviceLines.Count -gt 0) { $deviceLines[0].Matches[0].Groups[1].Value } else { "emulator-5554" }

# 2.5. Auto-heal Android 9 x86 SurfaceFlinger VirtualDisplay Native Heap leak (~12 MB/min under scrcpy)
#      when reusing a warm emulator or QuickBoot snapshot, or if RAM is below target.
if ($SurfaceFlingerMaxMB -gt 0) {
    $health = Get-EmulatorHealth -DeviceSerial $serial
    $sfMB = $health.SurfaceFlingerMB
    $totalMB = $health.TotalMB
    $freeMB = $health.FreeMB
    $needsColdHeal = ($sfMB -ge $SurfaceFlingerMaxMB) -or ($totalMB -gt 0 -and $totalMB -lt ($MemoryMB - 512))
    if ($needsColdHeal) {
        Write-Output "Emulator memory guardrail triggered (surfaceflinger=${sfMB}MB [limit ${SurfaceFlingerMaxMB}MB], totalRAM=${totalMB}MB [target ${MemoryMB}MB], free=${freeMB}MB). Auto cold-booting to reclaim RAM..."
        $prevEap = $ErrorActionPreference
        $ErrorActionPreference = "Continue"
        & $adb -s $serial shell am force-stop com.socialquantum.acity 2>$null | Out-Null
        & $adb -s $serial emu kill 2>$null | Out-Null
        $ErrorActionPreference = $prevEap
        for ($w = 0; $w -lt 40; $w++) {
            $rem = @(Get-Process -Name "qemu-system-*", "emulator*" -ErrorAction SilentlyContinue).Count
            if ($rem -eq 0) { break }
            Start-Sleep -Milliseconds 500
        }
        Start-MegapolisEmulator -DisableSnapshot $true
        $prevEap = $ErrorActionPreference
        $ErrorActionPreference = "Continue"
        $devicesOut = & $adb devices 2>&1
        $ErrorActionPreference = $prevEap
        $deviceLines = @($devicesOut | Select-String -Pattern "^(\S+)\s+device$")
        $serial = if ($deviceLines.Count -gt 0) { $deviceLines[0].Matches[0].Groups[1].Value } else { "emulator-5554" }
        $health = Get-EmulatorHealth -DeviceSerial $serial
        Write-Output "Cold-boot healed: totalRAM=$($health.TotalMB)MB, free=$($health.FreeMB)MB, surfaceflinger=$($health.SurfaceFlingerMB)MB."
    } elseif ($sfMB -ge 0) {
        Write-Output "Emulator memory OK: totalRAM=${totalMB}MB, free=${freeMB}MB, surfaceflinger=${sfMB}MB (auto-heal threshold ${SurfaceFlingerMaxMB}MB)."
    }
}

# 3. Forward localhost port to host gateway
$prevEap = $ErrorActionPreference
$ErrorActionPreference = "Continue"
& $adb -s $serial reverse "tcp:$Port" "tcp:$Port" 2>&1 | Out-Null
$revExit = $LASTEXITCODE
$ErrorActionPreference = $prevEap
if ($revExit -ne 0) { throw "adb reverse failed with exit code $revExit" }
Write-Output "Configured adb reverse ($serial) tcp:$Port -> tcp:$Port"

# 4. Install the current local APK or upgrade the previous stock local package.
$repoRoot = Split-Path -Parent $PSScriptRoot
$previousApk = Join-Path $repoRoot "rebuild\local_service\data\Megapolis_4.07_native_static_iap_signed.apk"
$lowLatencyApk = Join-Path $repoRoot "rebuild\local_service\data\Megapolis_4.07_low_latency_signed.apk"
$catalogLookupApk = Join-Path $repoRoot "rebuild\local_service\data\Megapolis_4.07_catalog_lookup_signed.apk"
$roomScopeApk = Join-Path $repoRoot "rebuild\local_service\data\Megapolis_4.07_extra_object_room_scope_signed.apk"
$lowlandApk = Join-Path $repoRoot "rebuild\local_service\data\Megapolis_4.07_lowland_bounds_signed.apk"
$produceButtonLayoutApk = Join-Path $repoRoot "rebuild\local_service\data\Megapolis_4.07_produce_button_layout_signed.apk"
$room0BoundsApk = Join-Path $repoRoot "rebuild\local_service\data\Megapolis_4.07_room0_bounds_signed.apk"
$roomInfoBoundsApk = Join-Path $repoRoot "rebuild\local_service\data\Megapolis_4.07_room_info_bounds_signed.apk"
$imeInputApk = Join-Path $repoRoot "rebuild\local_service\data\Megapolis_4.07_ime_input_signed.apk"
$planeRoutePreselectApk = Join-Path $repoRoot "rebuild\local_service\data\Megapolis_4.07_plane_route_preselect_signed.apk"
$fastTextureLoadApk = Join-Path $repoRoot "rebuild\local_service\data\Megapolis_4.07_fast_texture_load_signed.apk"
$defaultApk = $previousApk
if (Test-Path -LiteralPath $lowLatencyApk) { $defaultApk = $lowLatencyApk }
if (Test-Path -LiteralPath $catalogLookupApk) { $defaultApk = $catalogLookupApk }
if (Test-Path -LiteralPath $roomScopeApk) { $defaultApk = $roomScopeApk }
if (Test-Path -LiteralPath $lowlandApk) { $defaultApk = $lowlandApk }
if (Test-Path -LiteralPath $produceButtonLayoutApk) { $defaultApk = $produceButtonLayoutApk }
if (Test-Path -LiteralPath $room0BoundsApk) { $defaultApk = $room0BoundsApk }
if (Test-Path -LiteralPath $roomInfoBoundsApk) { $defaultApk = $roomInfoBoundsApk }
if (Test-Path -LiteralPath $imeInputApk) { $defaultApk = $imeInputApk }
if (Test-Path -LiteralPath $planeRoutePreselectApk) { $defaultApk = $planeRoutePreselectApk }
if (Test-Path -LiteralPath $fastTextureLoadApk) { $defaultApk = $fastTextureLoadApk }
$prevEap = $ErrorActionPreference
$ErrorActionPreference = "Continue"
$pmPath = ""
for ($i = 0; $i -lt 10; $i++) {
    $pmPath = (& $adb -s $serial shell pm path com.socialquantum.acity 2>$null | Out-String).Trim()
    if ($pmPath -match "package:") { break }
    $pmReady = (& $adb -s $serial shell pm path android 2>$null | Out-String).Trim()
    if ($pmReady -match "package:") { break }
    Start-Sleep -Seconds 1
}
$ErrorActionPreference = $prevEap

$upgradePreviousApk = $false
if (-not $ReinstallApk -and $defaultApk -ne $previousApk) {
    if ($pmPath -match '(?m)^package:(/data/app/[-A-Za-z0-9_./+=]+/base\.apk)\s*$') {
        $installedPath = $Matches[1]
        $knownUpgrade = @{
            # Local 4.07 release from Dec 13, before the fixed lighthouse build.
            "3ad278cd483cfe1cca2f57715ca2a3139b30d6959657caecf9a1063775993e66" = "54988024"
            # Initial 0013 build before adding the native-window TCP wheel-zoom bridge to ACountryView.
            "a515c4bcb47ab4607d14663be4efe936f9f017c82839ff55ee4387d4a59b5773" = "54988024"
        }
        foreach ($olderApk in @($previousApk, $lowLatencyApk, $catalogLookupApk, $roomScopeApk, $lowlandApk, $produceButtonLayoutApk, $room0BoundsApk, $roomInfoBoundsApk, $imeInputApk, $planeRoutePreselectApk)) {
            if ($olderApk -ne $defaultApk -and (Test-Path -LiteralPath $olderApk)) {
                $olderPackage = Get-Item -LiteralPath $olderApk
                $knownUpgrade[(Get-FileHash -LiteralPath $olderApk).Hash] = [string]$olderPackage.Length
            }
        }
        # Require an exact package hash so deliberately selected custom builds stay installed.
        $installedSize = (& $adb -s $serial shell stat -c %s $installedPath | Out-String).Trim()
        if ($knownUpgrade.Values -contains $installedSize) {
            $installedHash = (& $adb -s $serial shell sha256sum $installedPath | Out-String).Trim().Split(" ")[0]
            $upgradePreviousApk = $knownUpgrade[$installedHash] -eq $installedSize
        }
    }
}

if (($ReinstallApk -or $upgradePreviousApk -or ($pmPath -notmatch "package:")) -and (Test-Path $defaultApk)) {
    Write-Output "Installing $(Split-Path -Leaf $defaultApk) onto $serial ..."
    $prevEap = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    & $adb -s $serial install -r $defaultApk 2>&1 | Out-String | Write-Output
    $instExit = $LASTEXITCODE
    $ErrorActionPreference = $prevEap
    if ($instExit -ne 0) { throw "Failed to install APK (exit=$instExit)" }
}

# 4.5. Auto-sync adapted core static files if missing or stale (e.g. after QuickBoot snapshot load or repo update)
$staticRoot = Join-Path $repoRoot "rebuild\local_service\data\rev83782-test-static-root"
$remoteDataDir = "/sdcard/Android/data/com.socialquantum.acity"
$syncCoreFiles = @(
    @{ Src = "city_earth_407.dat"; Dst = "city_earth.dat.108" },
    @{ Src = "city_hierarchy_407.yml"; Dst = "city_hierarchy.yml.108" },
    @{ Src = "city_items_2_407.bin"; Dst = "city_items_2.bin.108" },
    @{ Src = "city_options_407.yml"; Dst = "city_options.yml.108" },
    @{ Src = "city_options_407.yml"; Dst = "city_options.yml.135" },
    @{ Src = "city_quests_407.yml"; Dst = "city_quests.yml.108" },
    @{ Src = "iCity\textures_2_png.plist"; Dst = "textures_2.plist.108" },
    @{ Src = "iCity\ui\object_images.city@2x.zip"; Dst = "object_images.city@2x.zip.108" },
    @{ Src = "iCity\ui\update_city\client_images_update\client_images_update.city32@2x.zip"; Dst = "client_images_update.city32@2x.zip.108" },
    @{ Src = "iCity\ui\font_zh.zip"; Dst = "font_zh.zip" }
)
if (Test-Path $staticRoot) {
    $remotePaths = ($syncCoreFiles | ForEach-Object { "$remoteDataDir/$($_.Dst)" }) -join " "
    $prevEap = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    $md5Lines = & $adb -s $serial shell "md5sum $remotePaths 2>/dev/null" 2>$null
    $ErrorActionPreference = $prevEap
    $remoteHashes = @{}
    foreach ($line in @($md5Lines)) {
        if ("$line" -match '^\s*([0-9a-fA-F]{32})\s+(\S+)') {
            $remoteHashes[$Matches[2].Trim()] = $Matches[1].ToLowerInvariant()
        }
    }
    $toPush = @()
    foreach ($item in $syncCoreFiles) {
        $srcPath = Join-Path $staticRoot $item.Src
        if (-not (Test-Path $srcPath)) { continue }
        $localHash = (Get-FileHash -Path $srcPath -Algorithm MD5).Hash.ToLowerInvariant()
        $rPath = "$remoteDataDir/$($item.Dst)"
        if ($remoteHashes[$rPath] -ne $localHash) {
            $toPush += @{ SrcPath = $srcPath; Dst = $item.Dst; RemotePath = $rPath }
        }
    }
    if ($toPush.Count -gt 0) {
        Write-Output "Syncing $($toPush.Count) updated 4.07 static asset(s) to $serial ..."
        $prevEap = $ErrorActionPreference
        $ErrorActionPreference = "Continue"
        & $adb -s $serial shell am force-stop com.socialquantum.acity 2>$null | Out-Null
        & $adb -s $serial shell mkdir -p $remoteDataDir 2>$null | Out-Null
        foreach ($p in $toPush) {
            Write-Output "  -> $($p.Dst)"
            & $adb -s $serial push $p.SrcPath $p.RemotePath 2>&1 | Out-Null
            if ($LASTEXITCODE -ne 0) { throw "Failed to push $($p.Dst) to $serial" }
            if ($p.Dst -eq "city_quests.yml.108") {
                # Clear client local cached state XML so old pre-407 quests do not linger across questline updates.
                & $adb -s $serial shell "rm -f $remoteDataDir/social_quantum_*_state.xml*" 2>$null | Out-Null
            }
        }
        $ErrorActionPreference = $prevEap
    }
}

# 5. Apply the requested language, or initialize a missing preference to Simplified Chinese.
if ($Lang) {
    & $switchLang -Lang $Lang -AdbPath $adb -Serial $serial -NoRelaunch
} elseif (-not $SkipLaunchApp) {
    & $switchLang -Lang zh -AdbPath $adb -Serial $serial -OnlyIfUnset -NoRelaunch
}

# 5.5. Enable preinstalled Google Pinyin IME when still on stock English LatinIME (preserving any custom IME),
#      and keep soft IME visible alongside hardware/UHID keyboards so PlatformUI layout detection stays open.
$pinyinIme = "com.google.android.inputmethod.pinyin/.PinyinIME"
$stockLatinIme = "com.google.android.inputmethod.latin/com.android.inputmethod.latin.LatinIME"
$prevEap = $ErrorActionPreference
$ErrorActionPreference = "Continue"
$allImes = (& $adb -s $serial shell "ime list -a -s" 2>$null | Out-String)
if ($allImes -match [regex]::Escape($pinyinIme)) {
    $curIme = (& $adb -s $serial shell "settings get secure default_input_method" 2>$null | Out-String).Trim()
    $wantZhIme = (-not $Lang) -or ($Lang -eq "zh")
    if ($wantZhIme -and ((-not $curIme) -or ($curIme -eq "null") -or ($curIme -eq $stockLatinIme))) {
        & $adb -s $serial shell "pm grant com.google.android.inputmethod.pinyin android.permission.READ_CONTACTS" 2>$null | Out-Null
        & $adb -s $serial shell "ime enable $pinyinIme" 2>$null | Out-Null
        & $adb -s $serial shell "ime set $pinyinIme" 2>$null | Out-Null
        Write-Output "Enabled Chinese IME ($pinyinIme) on $serial."
    }
}
& $adb -s $serial shell "settings put secure show_ime_with_hard_keyboard 1" 2>$null | Out-Null
$ErrorActionPreference = $prevEap

# 6. Launch Megapolis 4.07 APK
if (-not $SkipLaunchApp) {
    Write-Output "Launching com.socialquantum.acity ..."
    $prevEap = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    $monkeyExit = 1
    $monkeyOut = ""
    for ($attempt = 1; $attempt -le 5; $attempt++) {
        $monkeyOut = (& $adb -s $serial shell monkey -p com.socialquantum.acity -c android.intent.category.LAUNCHER 1 2>&1 | Out-String).Trim()
        $monkeyExit = $LASTEXITCODE
        if ($monkeyExit -eq 0) { break }
        Start-Sleep -Seconds 1
    }
    $ErrorActionPreference = $prevEap
    if ($monkeyExit -ne 0) { throw "Failed to launch com.socialquantum.acity (exit=$monkeyExit): $monkeyOut" }
    Write-Output "Megapolis 4.07 launched."
}

# 6.5. Native emulator window mouse-wheel zoom bridge (Windows WH_MOUSE_LL -> adb forward -> ACountryView)
$wheelBridgeProc = $null
if ((-not $Desktop) -and (-not $Headless)) {
    $wheelPort = 16885
    $emuConsolePort = 5554
    if ($serial -match '^emulator-(\d+)$') {
        $emuConsolePort = [int]$Matches[1]
        $wheelPort = 16885 + ($emuConsolePort - 5554)
    }
    $prevEap = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    & $adb -s $serial forward "tcp:$wheelPort" "tcp:16885" 2>&1 | Out-Null
    $fwdExit = $LASTEXITCODE
    $ErrorActionPreference = $prevEap

    $wheelBridgeScript = Join-Path $repoRoot "rebuild\local_service\tools\wheel_zoom_bridge.py"
    $pyExe = "C:\Python314\python.exe"
    if (-not (Test-Path -LiteralPath $pyExe)) {
        $pyCmd = Get-Command python -ErrorAction SilentlyContinue
        if ($pyCmd) { $pyExe = $pyCmd.Source }
    }
    $emulatorDir = [IO.Path]::GetFullPath((Join-Path $AndroidSdk "emulator"))
    $qemuDir = (Join-Path $emulatorDir "qemu") + "\"
    $avdArgPattern = '(?:^|\s)-avd\s+(?:"{0}"|{0})(?=\s|$)' -f [regex]::Escape($AvdName)
    $qemuProcs = @(Get-CimInstance Win32_Process -Filter "Name LIKE 'qemu-system-%'" -ErrorAction SilentlyContinue |
        Where-Object {
            $_.ExecutablePath -and $_.CommandLine -match $avdArgPattern -and
            $_.ExecutablePath.StartsWith($qemuDir, [StringComparison]::OrdinalIgnoreCase)
        })
    $qemuTarget = $qemuProcs | Where-Object { $_.CommandLine -match "(?:^|\s)-port\s+$emuConsolePort(?:\s|$)" } | Select-Object -First 1
    if (-not $qemuTarget) { $qemuTarget = $qemuProcs | Select-Object -First 1 }

    if ($fwdExit -eq 0 -and $qemuTarget -and (Test-Path -LiteralPath $wheelBridgeScript) -and (Test-Path -LiteralPath $pyExe)) {
        $staleBridges = Get-CimInstance Win32_Process -Filter "Name LIKE 'python%'" -ErrorAction SilentlyContinue |
            Where-Object { $_.CommandLine -and $_.CommandLine -match 'wheel_zoom_bridge\.py' -and $_.CommandLine -match "--port\s+$wheelPort\b" }
        foreach ($sb in @($staleBridges)) {
            Stop-Process -Id $sb.ProcessId -Force -ErrorAction SilentlyContinue
        }
        $wheelBridgeProc = Start-Process -FilePath $pyExe -ArgumentList @($wheelBridgeScript, "--qemu-pid", "$($qemuTarget.ProcessId)", "--port", "$wheelPort") -WindowStyle Hidden -PassThru
        Write-Output "Started native wheel-zoom bridge (PID=$($wheelBridgeProc.Id), QEMU=$($qemuTarget.ProcessId), tcp:$wheelPort -> 16885)."
    }
}

# 7. Desktop scrcpy shell (foreground window; auto-cleanup on window close)
if ($Desktop) {
    # Force scrcpy to reuse Android SDK's adb.exe so adb reverse tunnel is never reset.
    $env:ADB = $adb
    $effectiveBitRate = if ($VideoBitRate) {
        $VideoBitRate
    } elseif ($VideoMaxSize -gt 0 -and $VideoMaxSize -le 1280) {
        "8M"
    } else {
        # Match API 28 x86 OMX.google.h264.encoder max bitrate ceiling (20000000 bps).
        "20M"
    }
    $scrcpyArgs = @(
        "--serial=$serial",
        "--window-title=Megapolis 4.07",
        "--no-audio",
        "--max-fps=60",
        "--video-bit-rate=$effectiveBitRate",
        "--keyboard=$KeyboardMode",
        "--stay-awake"
    )
    if ($VideoMaxSize -gt 0) {
        $scrcpyArgs += "--max-size=$VideoMaxSize"
    }
    if ($Fullscreen) {
        $scrcpyArgs += "--fullscreen"
    } elseif ($WindowWidth -gt 0) {
        $scrcpyArgs += "--window-width=$WindowWidth"
    }
    if ($Borderless) {
        $scrcpyArgs += "--window-borderless"
    }

    Write-Output ""
    Write-Output "=== Megapolis 4.07 Desktop Shell (RTX host GPU + scrcpy) ==="
    Write-Output "  Left Click / Drag : Tap & pan city map"
    Write-Output "  Mouse Wheel       : Zoom in/out at cursor (ACountryView wheel bridge)"
    Write-Output "  Ctrl + Left Drag  : Continuous pinch-to-zoom"
    Write-Output "  Right Click       : Back / dismiss dialog"
    Write-Output "  Chinese Input     : Type Pinyin directly (Space=commit, Enter=confirm, Esc=hide, Alt+V=paste)"
    Write-Output "  Close Window      : Auto-save & stop emulator/gateway (pass -KeepRunningOnExit to keep warm)"
    Write-Output ""

    try {
        $prevEap = $ErrorActionPreference
        $ErrorActionPreference = "Continue"
        & $resolvedScrcpy @scrcpyArgs
        $ErrorActionPreference = $prevEap
    } finally {
        if (-not $KeepRunningOnExit) {
            Write-Output "Desktop window closed; shutting down Megapolis cleanly..."
            & $stopGame -Port $Port -AndroidSdk $AndroidSdk -AvdName $AvdName
        } else {
            Write-Output "Desktop window closed (-KeepRunningOnExit set; emulator & gateway kept running)."
        }
    }
} elseif ($WaitForExit -and (-not $Headless)) {
    $emulatorDir = [IO.Path]::GetFullPath((Join-Path $AndroidSdk "emulator"))
    $emulatorExe = Join-Path $emulatorDir "emulator.exe"
    $qemuDir = (Join-Path $emulatorDir "qemu") + "\"
    $avdArgPattern = '(?:^|\s)-avd\s+(?:"{0}"|{0})(?=\s|$)' -f [regex]::Escape($AvdName)

    Write-Output ""
    Write-Output "=== Megapolis 4.07 Native Emulator Window (Host GPU direct, zero H.264 compression) ==="
    Write-Output "  Display           : $NativeSkin @ ${NativeDpi} dpi (INTERFACE_PARADIGM_HIRES, 1:1 RTX GL output)"
    Write-Output "  Left Click / Drag : Tap & pan city map (0013 instant tile loading active)"
    Write-Output "  Mouse Wheel       : Zoom in/out at cursor (native wheel bridge -> ACountryView)"
    Write-Output "  Ctrl + Left Drag  : Built-in emulator 2-finger pinch-to-zoom"
    Write-Output "  Close Window      : Auto-stop gateway cleanly (pass -KeepRunningOnExit to keep warm)"
    Write-Output "  Scrcpy Fallback   : Pass -Desktop if you ever want the legacy scrcpy shell"
    Write-Output ""

    try {
        $targetProcs = @(Get-CimInstance Win32_Process -Filter "Name = 'emulator.exe' OR Name LIKE 'qemu-system-%'" -ErrorAction SilentlyContinue |
            Where-Object {
                $_.ExecutablePath -and $_.CommandLine -match $avdArgPattern -and
                ($_.ExecutablePath -eq $emulatorExe -or
                    ($_.Name -like 'qemu-system-*.exe' -and
                        $_.ExecutablePath.StartsWith($qemuDir, [StringComparison]::OrdinalIgnoreCase)))
            })
        if ($targetProcs.Count -gt 0) {
            Wait-Process -Id $targetProcs.ProcessId -ErrorAction SilentlyContinue
        }
    } finally {
        if ($wheelBridgeProc -and (-not $wheelBridgeProc.HasExited)) {
            Stop-Process -Id $wheelBridgeProc.Id -Force -ErrorAction SilentlyContinue
        }
        if (-not $KeepRunningOnExit) {
            Write-Output "Emulator window closed; shutting down Megapolis gateway cleanly..."
            & $stopGame -Port $Port -AndroidSdk $AndroidSdk -AvdName $AvdName
        } else {
            Write-Output "Emulator window closed (-KeepRunningOnExit set; gateway kept running)."
        }
    }
}
