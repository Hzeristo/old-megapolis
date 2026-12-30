[CmdletBinding()]
param(
    [ValidateSet("river", "west", "cbd", "deco", "overview")]
    [string]$View = "river",
    [switch]$FourK,
    [switch]$Fullscreen,
    [switch]$Rebuild,
    [switch]$HiddenTest,
    [switch]$Play,
    [ValidatePattern('^[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}$')]
    [string]$Rehearsal,
    [switch]$Reference,
    [ValidateSet("both", "city", "quests", "off", "compare")]
    [string]$Incremental = "both",
    [ValidateSet("native", "serial", "off", "compare")]
    [string]$Prerequisites = "native",
    [ValidateSet("native", "off", "compare")]
    [string]$SpatialIndex = "native",
    [ValidateSet("native", "off", "compare")]
    [string]$SpriteRuns = "native",
    [ValidateSet("direct", "indexed", "stream", "shared", "packed")]
    [string]$SpriteBuffers = "packed",
    [ValidateRange(0,4)]
    [int]$DecodeThreads = 2,
    [ValidateSet("off", "frames", "textures", "all")]
    [string]$DecodePrefetch = "frames",
    [switch]$Metrics,
    [switch]$FullTiming,
    [ValidateRange(0,10000000)]
    [int]$JitPeriod = 65536,
    [ValidateSet("guarded", "control", "eliminate")]
    [string]$Registers = "guarded",
    [switch]$Parallel,
    [switch]$NoTextureCache,
    [ValidateRange(0,240)]
    [int]$Fps = 60,
    [string]$Snapshot = "auto"
)
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $true
if ($Reference -and $PSBoundParameters.ContainsKey('Incremental') -and $Incremental -ne 'off') {
    throw '完整参考模式不启用增量刷新。'
}
if ($Reference -and $PSBoundParameters.ContainsKey('Prerequisites') -and $Prerequisites -ne 'off') {
    throw '完整参考模式不启用任务前置条件预计算。'
}
if ($Reference -and $PSBoundParameters.ContainsKey('SpatialIndex') -and $SpatialIndex -ne 'off') {
    throw '完整参考模式不启用场景索引加速。'
}
if ($Reference -and (($PSBoundParameters.ContainsKey('SpriteRuns') -and $SpriteRuns -ne 'off') -or
    ($PSBoundParameters.ContainsKey('DecodeThreads') -and $DecodeThreads))) {
    throw '完整参考模式不接管精灵遍历或异步解码。'
}
if (($Incremental -eq 'compare' -or $Prerequisites -eq 'compare' -or $SpatialIndex -eq 'compare' -or
     $SpriteRuns -eq 'compare') -and $Play -and !$Rehearsal) {
    throw '对拍仅用于隔离预览或读写排练。'
}
$work = [IO.Path]::GetFullPath("$PSScriptRoot\..\local_service\data\scratch-winhost")
$bin = "$work\out\win64\city_host.exe"
$guest = "$work\out\guest.bin"
$needsBuild = !(Test-Path -LiteralPath $bin) -or !(Test-Path -LiteralPath $guest)
if (!$needsBuild) {
    $built = (Get-Item -LiteralPath $bin).LastWriteTimeUtc
    $inputs = @(Get-Item -LiteralPath "$PSScriptRoot\CMakeLists.txt","$PSScriptRoot\build.ps1")
    $inputs += Get-ChildItem -LiteralPath "$PSScriptRoot\src" -File | Where-Object Extension -NE '.S'
    $newSource = $inputs | Where-Object LastWriteTimeUtc -GT $built | Select-Object -First 1
    $needsBuild = $newSource -or ((Get-Item -LiteralPath "$PSScriptRoot\src\guest.S").LastWriteTimeUtc -gt (Get-Item -LiteralPath $guest).LastWriteTimeUtc)
}
if ($Rebuild -or $needsBuild) {
    Write-Host '正在构建 Windows 宿主…'
    & "$PSScriptRoot\build.ps1"
}
$name = 'desktop-' + [Guid]::NewGuid().ToString('N').Substring(0,8)
$rate = if ($PSBoundParameters.ContainsKey('Fps')) { "$Fps" } else { 'auto' }
$launch = @('-B', $PSScriptRoot, '--name', $name, '--view', $View, '--fps', $rate)
if (($Play -or $Rehearsal) -and $PSBoundParameters.ContainsKey('Snapshot')) {
    throw '读写模式不接受预览快照。'
}
if ($Rehearsal) {
    $launch += @('--rehearsal', $Rehearsal)
    $mode = '隔离读写测试'
} elseif ($Play) {
    if ($HiddenTest -or $Reference) { throw '正式存档只支持交互式游戏，禁止用它做隐藏测试或性能对照。' }
    $launch += '--play'
    $mode = '正式存档'
} else {
    $launch += @('--snapshot', $Snapshot)
    $mode = '隔离预览'
}
if (!$Reference) {
    $spriteMode = if ($SpriteRuns -eq 'compare') { 'compare' } else { 'native' }
    $helperMode = if ($Incremental -eq 'compare') { 'guest' } else { 'native' }
    $launch += @(
        '--quests', $helperMode, '--fast-memory', '--inline-atomics',
        '--city-scans', 'native', '--strings', $helperMode,
        '--single-level', '--sprites', $spriteMode, '--upstream',
        '--sprite-buffers', $SpriteBuffers.ToLowerInvariant(),
        '--decode-threads', "$DecodeThreads", '--decode-prefetch', $DecodePrefetch.ToLowerInvariant(),
        '--png', 'native', '--gpu-cache',
        '--fast-pixels', '--fast-lz4', '--deflate', 'native', '--download-window', '48'
    )
    if ($Incremental -eq 'compare') {
        $launch += @('--city-totals', 'compare', '--quest-counts', 'compare')
    } else {
        if ($Incremental -in 'both', 'city') { $launch += @('--city-totals', 'native') }
        if ($Incremental -in 'both', 'quests') { $launch += @('--quest-counts', 'native') }
    }
    if ($Prerequisites -ne 'off') { $launch += @('--prerequisites', $Prerequisites.ToLowerInvariant()) }
    if ($SpatialIndex -ne 'off') { $launch += @('--spatial-index', $SpatialIndex.ToLowerInvariant()) }
    if ($SpriteRuns -ne 'off') { $launch += '--sprite-runs' }
    if (!$NoTextureCache) { $launch += '--texture-cache' }
}
if ($Parallel) {
    if ($Reference -or ($Play -and !$Rehearsal)) { throw '并行实验仅适用于加速配置下的隔离预览或排练。' }
    $launch += '--parallel'
}
if ($Metrics) { $launch += '--metrics' }
if ($FullTiming) { $launch += '--full-timing' }
if ($Registers -ne 'guarded' -and ($Play -or $Rehearsal)) { throw '寄存器实验只支持隔离预览。' }
$launch += @('--registers', $Registers.ToLowerInvariant(), '--jit-period', "$JitPeriod")
if ($FourK) {
    $launch += @('--width','3840','--height','2160','--dpi','720','--ui-scale','0.667')
} else {
    $launch += @('--ui-scale','0.8')
}
if ($HiddenTest) {
    $limit = if ($Fps) { [Math]::Max(9000, $Fps * 150) } else { 100000 }
    $launch += @('--hidden-window','--frames',"$limit",'--timeout','800')
} else {
    $launch += '--window'
}
if ($Fullscreen) { $launch += '--fullscreen' }
Write-Host "Megapolis 4.07  |  Windows x64 + ARMv7  |  $mode"
Write-Host "会话目录  $work\$name"
if ($Play -and !$Rehearsal) {
    Write-Host '正式版使用原游戏存档。启动前会自动备份。关游戏窗口后请等本终端自动退出。' -ForegroundColor Yellow
} else {
    Write-Host '只使用存档副本。进度不会写回原游戏。'
}
Write-Host '加载约需一分钟，定位后建筑贴图会逐步补齐。'
Write-Host 'F1 河岸  F2 西岸  F3 北岸 CBD  F4 装饰艺术街区  F5 全景'
Write-Host '左键拖动地图，滚轮缩放。F11 切换全屏，F10 截图，Esc 返回。'
$PSNativeCommandUseErrorActionPreference = $false
& python @launch
exit $LASTEXITCODE
