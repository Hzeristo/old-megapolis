param(
    [int]$Port = 8765,
    [string]$AndroidSdk = "D:\Android\Sdk",
    [switch]$KeepEmulator,
    [switch]$KeepGateway,
    [string]$AvdName = "Megapolis_X86_API28"
)

$ErrorActionPreference = "Continue"
$adb = Join-Path $AndroidSdk "platform-tools\adb.exe"
$emulatorDir = [IO.Path]::GetFullPath((Join-Path $AndroidSdk "emulator"))
$emulatorExe = Join-Path $emulatorDir "emulator.exe"
$qemuDir = (Join-Path $emulatorDir "qemu") + "\"
$avdArgPattern = '(?:^|\s)-avd\s+(?:"{0}"|{0})(?=\s|$)' -f [regex]::Escape($AvdName)

function Get-TargetAvdProcesses {
    Get-CimInstance Win32_Process -Filter "Name = 'emulator.exe' OR Name LIKE 'qemu-system-%'" |
        Where-Object {
            $_.ExecutablePath -and $_.CommandLine -match $avdArgPattern -and
            ($_.ExecutablePath -eq $emulatorExe -or
                ($_.Name -like 'qemu-system-*.exe' -and
                    $_.ExecutablePath.StartsWith($qemuDir, [StringComparison]::OrdinalIgnoreCase)))
        }
}

function Invoke-ShutdownAdb {
    param([string[]]$Arguments)

    $process = [Diagnostics.Process]::new()
    $process.StartInfo.FileName = $adb
    # Arguments always come from fixed tokens and numeric emulator serials.
    $process.StartInfo.Arguments = $Arguments -join " "
    $process.StartInfo.UseShellExecute = $false
    $process.StartInfo.CreateNoWindow = $true
    $process.StartInfo.RedirectStandardOutput = $true
    $process.StartInfo.RedirectStandardError = $true
    try {
        [void]$process.Start()
        $stdout = $process.StandardOutput.ReadToEndAsync()
        $stderr = $process.StandardError.ReadToEndAsync()
        if (-not $process.WaitForExit(5000) -or -not $stdout.Wait(1000) -or -not $stderr.Wait(1000)) {
            if (-not $process.HasExited) { $process.Kill() }
            Write-Warning "adb $($Arguments -join ' ') timed out."
            return
        }
        [pscustomobject]@{ ExitCode = $process.ExitCode; Output = $stdout.Result }
    } catch {
        Write-Warning "adb $($Arguments -join ' ') failed: $_"
    } finally {
        $process.Dispose()
    }
}

$avdProcesses = @(Get-TargetAvdProcesses)
if (Test-Path -LiteralPath $adb) {
    $devices = Invoke-ShutdownAdb @("devices")
    $serials = @([regex]::Matches([string]$devices.Output, '(?m)^(emulator-\d+)\s+\S+') |
        ForEach-Object { $_.Groups[1].Value })
    if ($avdProcesses.Count -gt 0) {
        # The host console can remain reachable when the guest is missing from adb devices.
        $serials += @(Get-NetTCPConnection -State Listen -OwningProcess $avdProcesses.ProcessId -ErrorAction SilentlyContinue |
            Where-Object { $_.LocalPort -ge 5554 -and $_.LocalPort -le 5682 -and $_.LocalPort % 2 -eq 0 } |
            ForEach-Object { "emulator-$($_.LocalPort)" })
    }
    foreach ($serial in ($serials | Select-Object -Unique)) {
        $name = Invoke-ShutdownAdb @("-s", $serial, "emu", "avd", "name")
        if (-not $name -or $name.ExitCode -ne 0 -or ($name.Output -split '\r?\n', 2)[0].Trim() -ne $AvdName) {
            continue
        }

        $serialArgPattern = '(?:^|\s|")--serial={0}(?=\s|"|$)' -f $serial
        $scrcpyProcs = Get-CimInstance Win32_Process -Filter "Name = 'scrcpy.exe'" |
            Where-Object { $_.CommandLine -match 'Megapolis' -and $_.CommandLine -match $serialArgPattern }
        foreach ($sp in $scrcpyProcs) {
            Stop-Process -Id $sp.ProcessId -Force -ErrorAction SilentlyContinue
        }

        Write-Output "Force-stopping com.socialquantum.acity on $serial ..."
        $appStop = Invoke-ShutdownAdb @("-s", $serial, "shell", "am", "force-stop", "com.socialquantum.acity")
        if (-not $appStop -or $appStop.ExitCode -ne 0) {
            Write-Warning "Could not stop the app through Android on $serial."
        }
        if (-not $KeepEmulator) {
            Write-Output "Closing AVD '$AvdName' ($serial) through its emulator console ..."
            $shutdown = Invoke-ShutdownAdb @("-s", $serial, "emu", "kill")
            if (-not $shutdown -or $shutdown.ExitCode -ne 0 -or $shutdown.Output -notmatch '(?m)^OK') {
                Write-Warning "The emulator console did not confirm shutdown for $serial."
            }
        }
    }
}

$remaining = @()
if (-not $KeepEmulator -and $avdProcesses.Count -gt 0) {
    foreach ($avdPid in $avdProcesses.ProcessId) {
        $bridges = Get-CimInstance Win32_Process -Filter "Name LIKE 'python%'" -ErrorAction SilentlyContinue |
            Where-Object { $_.CommandLine -and $_.CommandLine -match 'wheel_zoom_bridge\.py' -and $_.CommandLine -match "--qemu-pid\s+$avdPid\b" }
        foreach ($bp in @($bridges)) {
            Stop-Process -Id $bp.ProcessId -Force -ErrorAction SilentlyContinue
        }
    }
    Wait-Process -Id $avdProcesses.ProcessId -Timeout 15 -ErrorAction SilentlyContinue
    $remaining = @(Get-TargetAvdProcesses | Where-Object { $_.ProcessId -in $avdProcesses.ProcessId })
    foreach ($process in $remaining) {
        Write-Warning "AVD '$AvdName' is still running. Terminating $($process.Name) PID=$($process.ProcessId)."
        Stop-Process -Id $process.ProcessId -Force
    }
    if ($remaining.Count -gt 0) {
        Wait-Process -Id $remaining.ProcessId -Timeout 5 -ErrorAction SilentlyContinue
        $remaining = @(Get-TargetAvdProcesses | Where-Object { $_.ProcessId -in $avdProcesses.ProcessId })
    }
}

# Stop local gateway process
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

if ($remaining.Count -gt 0) {
    throw "AVD '$AvdName' is still running (PIDs $($remaining.ProcessId -join ', '))."
}
Write-Output "Stop complete."
