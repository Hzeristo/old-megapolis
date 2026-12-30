param(
    [string]$HostAddr = "127.0.0.1",
    [int]$Port = 8765,
    [string]$DbPath = "",
    [string]$LogPath = "",
    [string]$PythonExe = "C:\Python314\python.exe",
    [switch]$OnlineCdn,
    [string]$CdnUpstream = "https://cdn-city-int-2.socialquantum.com",
    [switch]$Background
)

$ErrorActionPreference = "Stop"

$repoRoot = Split-Path -Parent $PSScriptRoot
$serviceRoot = Join-Path $repoRoot "rebuild\local_service"
$dataDir = Join-Path $serviceRoot "data"
$staticRoot = Join-Path $dataDir "rev83782-test-static-root"
$serverConfig = Join-Path $staticRoot "def_apps_ios.yml"
$legacyCatalog = Join-Path $dataDir "city_items_407_catalog.json"
$cdnCacheDir = Join-Path $dataDir "cdn_rev83782_asset_cache"

if (-not $DbPath) { $DbPath = Join-Path $dataDir "megapolis-live-verify.db" }
if (-not $LogPath) { $LogPath = Join-Path $dataDir "gateway-requests.jsonl" }

if (-not (Test-Path $PythonExe)) {
    $cmd = Get-Command python -ErrorAction SilentlyContinue
    if ($cmd) { $PythonExe = $cmd.Source } else { throw "Python executable not found: $PythonExe" }
}
foreach ($reqPath in @($staticRoot, $serverConfig, $legacyCatalog, $cdnCacheDir)) {
    if (-not (Test-Path $reqPath)) {
        throw "Required local asset path missing: $reqPath"
    }
}

# Check if port is already listening
$tcp = New-Object System.Net.Sockets.TcpClient
$alreadyListening = $false
try {
    $iar = $tcp.BeginConnect($HostAddr, $Port, $null, $null)
    if ($iar.AsyncWaitHandle.WaitOne(300, $false)) {
        $tcp.EndConnect($iar)
        $alreadyListening = $true
    }
} catch {
    $alreadyListening = $false
} finally {
    $tcp.Close()
}

if ($alreadyListening) {
    Write-Output "Megapolis gateway is already listening on http://${HostAddr}:${Port} (reuse active instance, or run scripts\stop_game.ps1 first)."
    exit 0
}

$argList = @(
    "-u", "-m", "megapolis_local_service.gateway",
    "--host", $HostAddr,
    "--port", "$Port",
    "--db", $DbPath,
    "--static-root", $staticRoot,
    "--server-config", $serverConfig,
    "--config-endpoint", "${HostAddr}:${Port}/city_server_local",
    "--revision", (Get-Content -LiteralPath (Join-Path $serviceRoot "content\static_revision.txt") -Raw).Trim(),
    "--legacy-catalog", $legacyCatalog,
    "--cdn-cache-dir", $cdnCacheDir,
    "--log", $LogPath
)

if ($OnlineCdn) {
    $argList += @("--cdn-upstream", $CdnUpstream)
    $modeLabel = "CDN write-through ($CdnUpstream)"
} else {
    $modeLabel = "pure-offline"
}

$env:PYTHONPATH = Join-Path $serviceRoot "src"

if ($Background) {
    $stdoutLog = Join-Path $dataDir "gateway-stdout.log"
    $stderrLog = Join-Path $dataDir "gateway-stderr.log"
    $proc = Start-Process -FilePath $PythonExe -ArgumentList $argList -WorkingDirectory $serviceRoot -RedirectStandardOutput $stdoutLog -RedirectStandardError $stderrLog -WindowStyle Hidden -PassThru
    $ready = $false
    for ($i = 0; $i -lt 30; $i++) {
        Start-Sleep -Milliseconds 200
        if ($proc.HasExited) {
            throw "Gateway exited early with code $($proc.ExitCode). Check $stderrLog"
        }
        $probe = New-Object System.Net.Sockets.TcpClient
        try {
            $iar = $probe.BeginConnect($HostAddr, $Port, $null, $null)
            if ($iar.AsyncWaitHandle.WaitOne(200, $false)) {
                $probe.EndConnect($iar)
                $ready = $true
                break
            }
        } catch {} finally {
            $probe.Close()
        }
    }
    if (-not $ready) {
        throw "Gateway started (PID=$($proc.Id)) but did not open ${HostAddr}:${Port} within 6s. Check $stderrLog"
    }
    Write-Output "Gateway started in background (PID=$($proc.Id), mode=$modeLabel) on http://${HostAddr}:${Port}"
    Write-Output "DB: $DbPath"
    Write-Output "Logs: $stdoutLog | $LogPath"
    exit 0
}

Write-Output "Starting Megapolis gateway in foreground (mode=$modeLabel) on http://${HostAddr}:${Port} ..."
Write-Output "DB: $DbPath"
Push-Location $serviceRoot
try {
    & $PythonExe @argList
} finally {
    Pop-Location
}
