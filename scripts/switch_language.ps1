param(
    [ValidateSet("", "zh", "en", "ru", "de", "fr", "es", "pt", "it", "jp", "ko", "tr")]
    [string]$Lang = "",
    [string]$AdbPath = "D:\Android\Sdk\platform-tools\adb.exe",
    [int]$Port = 8765,
    [switch]$Show,
    [switch]$NoRelaunch
)

$ErrorActionPreference = "Stop"

# Language enum IDs verified from 4.07 libaCity.so get_language_prefix (0x01d05e5c)
$LangMap = @{
    ru = 1; en = 2; de = 3; ko = 4; fr = 5; zh = 6; es = 8; jp = 9; pt = 10; it = 11; tr = 12
}
$ReverseMap = @{}
foreach ($k in $LangMap.Keys) { $ReverseMap["$($LangMap[$k])"] = $k }

$remoteDir = "/sdcard/Android/data/com.socialquantum.acity"
$tmpFile = Join-Path $env:TEMP "megapolis_preferences_switch.txt"

if ($Show -or -not $Lang) {
    & $AdbPath pull "$remoteDir/preferences.txt" $tmpFile | Out-Null
    $cur = (Get-Content -Path $tmpFile -Encoding UTF8 | Where-Object { $_ -match '^language_selected_language=' }) -replace '^language_selected_language=', ''
    Remove-Item $tmpFile -ErrorAction SilentlyContinue
    if (-not $cur) {
        Write-Output "Current language: unset (defaults to ru [1])"
    } else {
        $name = if ($ReverseMap.ContainsKey($cur)) { $ReverseMap[$cur] } else { "unknown" }
        Write-Output "Current language: $name (enum=$cur)"
    }
    Write-Output "Supported values: zh, en, ru, de, fr, es, pt, it, jp, ko, tr"
    exit 0
}

$code = $LangMap[$Lang]

Write-Output "Stopping com.socialquantum.acity ..."
& $AdbPath shell am force-stop com.socialquantum.acity | Out-Null

Write-Output "Updating preferences.txt -> language_selected_language=$code ($Lang)..."
& $AdbPath pull "$remoteDir/preferences.txt" $tmpFile | Out-Null

$lines = Get-Content -Path $tmpFile -Encoding UTF8
$filtered = $lines | Where-Object { $_ -notmatch '^language_selected_language=' }
$filtered += "language_selected_language=$code"
$sorted = $filtered | Sort-Object
[System.IO.File]::WriteAllText($tmpFile, (($sorted -join "`n") + "`n"), (New-Object System.Text.UTF8Encoding($false)))

& $AdbPath push $tmpFile "$remoteDir/preferences.txt" | Out-Null
Remove-Item $tmpFile -ErrorAction SilentlyContinue

if (-not $NoRelaunch) {
    & $AdbPath reverse "tcp:$Port" "tcp:$Port" | Out-Null
    Write-Output "Launching Megapolis in language '$Lang' (enum=$code)..."
    & $AdbPath shell monkey -p com.socialquantum.acity -c android.intent.category.LAUNCHER 1 | Out-Null
}
Write-Output "Done."
