param(
    [ValidateSet("", "zh", "en", "ru", "de", "fr", "es", "pt", "it", "jp", "ko", "tr")]
    [string]$Lang = "",
    [string]$AdbPath = "D:\Android\Sdk\platform-tools\adb.exe",
    [int]$Port = 8765,
    [switch]$Show,
    [switch]$NoRelaunch,
    [string]$Serial = "",
    [switch]$OnlyIfUnset
)

$ErrorActionPreference = "Stop"

# Language enum IDs verified from 4.07 libaCity.so get_language_prefix (0x01d05e5c)
$LangMap = @{
    ru = 1; en = 2; de = 3; ko = 4; fr = 5; zh = 6; es = 8; jp = 9; pt = 10; it = 11; tr = 12
}
$ReverseMap = @{}
foreach ($k in $LangMap.Keys) { $ReverseMap["$($LangMap[$k])"] = $k }

$remoteDir = "/sdcard/Android/data/com.socialquantum.acity"
$remoteFile = "$remoteDir/preferences.txt"
$adbDeviceArgs = @()
if ($Serial) { $adbDeviceArgs = @("-s", $Serial) }

function Invoke-DeviceAdb {
    & $AdbPath @adbDeviceArgs @args
    if ($LASTEXITCODE -ne 0) {
        throw "adb $($args -join ' ') failed (exit=$LASTEXITCODE)."
    }
}

function Read-Preferences {
    $present = Invoke-DeviceAdb shell "if [ -e '$remoteFile' ]; then echo present; fi"
    if ($present -eq "present") {
        Invoke-DeviceAdb pull $remoteFile $tmpFile | Out-Null
        Get-Content -LiteralPath $tmpFile -Encoding UTF8
    }
}

function Get-SelectedLanguage {
    param([string[]]$Lines)
    $entry = $Lines | Where-Object { $_ -match '^language_selected_language=' } | Select-Object -Last 1
    return ([string]$entry -replace '^language_selected_language=', '')
}

$tmpFile = (New-TemporaryFile).FullName
try {
    if ($Show -or -not $Lang -or $OnlyIfUnset) {
        $current = Get-SelectedLanguage @(Read-Preferences)
        if ($Show -or -not $Lang) {
            if (-not $current) {
                Write-Output "Current language: unset (defaults to ru [1])"
            } else {
                $name = if ($ReverseMap.ContainsKey($current)) { $ReverseMap[$current] } else { "unknown" }
                Write-Output "Current language: $name (enum=$current)"
            }
            Write-Output "Supported values: zh, en, ru, de, fr, es, pt, it, jp, ko, tr"
            return
        }
        if ($ReverseMap.ContainsKey($current)) { return }
    }

    $code = $LangMap[$Lang]
    Write-Output "Stopping com.socialquantum.acity ..."
    Invoke-DeviceAdb shell am force-stop com.socialquantum.acity | Out-Null

    $lines = @(Read-Preferences)
    $current = Get-SelectedLanguage $lines
    if ($OnlyIfUnset -and $ReverseMap.ContainsKey($current)) { return }
    if ($current -ne "$code") {
        Write-Output "Updating preferences.txt -> language_selected_language=$code ($Lang)..."
        $updated = @($lines | Where-Object { $_ -notmatch '^language_selected_language=' })
        $updated += "language_selected_language=$code"
        [System.IO.File]::WriteAllText($tmpFile, (($updated -join "`n") + "`n"), (New-Object System.Text.UTF8Encoding($false)))

        Invoke-DeviceAdb shell mkdir -p $remoteDir | Out-Null
        Invoke-DeviceAdb push $tmpFile $remoteFile | Out-Null
    }

    if (-not $NoRelaunch) {
        Invoke-DeviceAdb reverse "tcp:$Port" "tcp:$Port" | Out-Null
        Write-Output "Launching Megapolis in language '$Lang' (enum=$code)..."
        Invoke-DeviceAdb shell monkey -p com.socialquantum.acity -c android.intent.category.LAUNCHER 1 | Out-Null
    }
    Write-Output "Done."
} finally {
    Remove-Item -LiteralPath $tmpFile -ErrorAction SilentlyContinue
}
