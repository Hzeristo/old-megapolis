[CmdletBinding()]
param(
    [string]$Sdk = "D:\Android\Sdk",
    [string]$Boost = "D:\anaconda3\Library\include",
    [string]$VS = "",
    [string]$Dynarmic = "",
    [string]$Prebuilt = ""
)
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $true
$work = [IO.Path]::GetFullPath("$PSScriptRoot\..\local_service\data\scratch-winhost")
$out = "$work\out"
$revision = '9d4582339990d4eae53f1dc7160686920fc2075c'
$ndk = "$Sdk\ndk\21.4.7075529\toolchains\llvm\prebuilt\windows-x86_64\bin"
[void][IO.Directory]::CreateDirectory($out)
if (!$Dynarmic) {
    $Dynarmic = "$work\dynarmic"
    if (!(Test-Path -LiteralPath $Dynarmic)) {
        git init -q "$Dynarmic"
        git -C "$Dynarmic" fetch -q --depth 1 https://github.com/yuzu-mirror/dynarmic.git $revision
        git -C "$Dynarmic" checkout -q --detach FETCH_HEAD
    }
}
if ((git -C $Dynarmic rev-parse HEAD) -ne $revision) {throw 'Unexpected Dynarmic revision'}
if (!$VS) {
    $vswhere = Join-Path ([Environment]::GetFolderPath('ProgramFilesX86')) 'Microsoft Visual Studio\Installer\vswhere.exe'
    $VS = & $vswhere -latest -products '*' -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath
}
if (!(Get-Command cl.exe -ErrorAction SilentlyContinue)) {
    & "$VS\Common7\Tools\Launch-VsDevShell.ps1" -Arch amd64 -HostArch amd64 -SkipAutomaticLocation | Out-Null
}
$env:PATH = "$VS\Common7\IDE\CommonExtensions\Microsoft\CMake\CMake\bin;$VS\Common7\IDE\CommonExtensions\Microsoft\CMake\Ninja;" + $env:PATH
# Only expose the portable Khronos headers, not the NDK's libc headers, to MSVC.
foreach ($relative in 'EGL\egl.h','EGL\eglplatform.h','GLES2\gl2.h','GLES2\gl2platform.h','KHR\khrplatform.h') {
    $header = Join-Path "$ndk\..\sysroot\usr\include" $relative
    $target = Join-Path "$out\android-headers" $relative
    [void][IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($target))
    if (!(Test-Path -LiteralPath $target) -or ((Get-FileHash -LiteralPath $header).Hash -ne (Get-FileHash -LiteralPath $target).Hash)) {
        Copy-Item -LiteralPath $header -Destination $target
    }
}
& "$ndk\clang.exe" --target=armv7a-linux-androideabi28 -c "$PSScriptRoot\src\guest.S" -o "$out\guest.o"
& "$ndk\ld.lld.exe" -Ttext=0x10000 -e _start "$out\guest.o" -o "$out\guest.elf"
& "$ndk\llvm-objcopy.exe" -O binary -j .text "$out\guest.elf" "$out\guest.bin"
cmake -S $PSScriptRoot -B $out -G Ninja -DCMAKE_BUILD_TYPE=Release "-DBoost_INCLUDE_DIR:PATH=$Boost" "-DA32_SDK:PATH=$Sdk" "-DA32_SOURCE:PATH=$Dynarmic" "-DA32_LIBS:PATH=$Prebuilt" *> "$work\configure.log"
cmake --build $out -j 6 --target city_host *> "$work\build.log"
Get-Item -LiteralPath "$out\win64\city_host.exe","$out\guest.bin" | Select-Object Name, Length
