param(
    [string]$AndroidRoot = "D:\Android",
    [string]$BuildDirectory = "build\android-armv7a",
    [switch]$BuildSmokeTest
)

$ErrorActionPreference = "Stop"
$sdkRoot = Join-Path $AndroidRoot "Sdk"
$cmake = Join-Path $sdkRoot "cmake\3.22.1\bin\cmake.exe"
$ninja = Join-Path $sdkRoot "cmake\3.22.1\bin\ninja.exe"
$ndk = Join-Path $sdkRoot "ndk\21.4.7075529"
$toolchain = Join-Path $ndk "build\cmake\android.toolchain.cmake"
$nativeRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$outputRoot = Join-Path $nativeRoot $BuildDirectory
$libraryPath = (Resolve-Path (Join-Path $nativeRoot "..\..\analysis\apk-dump\Megapolis_4.07_22480\apk-contents\lib\armeabi-v7a\libaCity.so")).Path
$originalLibrary = $libraryPath

foreach($required in @($cmake, $ninja, $toolchain, $originalLibrary)) {
    if(-not (Test-Path -LiteralPath $required)) {
        throw "Required native input is missing: $required"
    }
}

[Environment]::SetEnvironmentVariable("ANDROID_HOME", $sdkRoot, "User")
[Environment]::SetEnvironmentVariable("ANDROID_SDK_ROOT", $sdkRoot, "User")
[Environment]::SetEnvironmentVariable("ANDROID_NDK_HOME", $ndk, "User")
[Environment]::SetEnvironmentVariable("ANDROID_NDK_ROOT", $ndk, "User")
$env:ANDROID_HOME = $sdkRoot
$env:ANDROID_SDK_ROOT = $sdkRoot
$env:ANDROID_NDK_HOME = $ndk
$env:ANDROID_NDK_ROOT = $ndk

$smoke = if($BuildSmokeTest) { "ON" } else { "OFF" }
& $cmake -S $nativeRoot -B $outputRoot -G Ninja `
    "-DCMAKE_MAKE_PROGRAM=$ninja" `
    "-DCMAKE_TOOLCHAIN_FILE=$toolchain" `
    "-DANDROID_ABI=armeabi-v7a" `
    "-DANDROID_PLATFORM=android-28" `
    "-DMEGAPOLIS_NATIVE_SO=$originalLibrary" `
    "-DMEGAPOLIS_BUILD_SMOKE_TEST=$smoke"
if($LASTEXITCODE -ne 0) { throw "CMake configure failed with exit code $LASTEXITCODE" }

& $cmake --build $outputRoot --target megapolis_native_reconstruction
if($LASTEXITCODE -ne 0) { throw "Native reconstruction build failed with exit code $LASTEXITCODE" }

Write-Host "configured: $outputRoot"
Write-Host "ndk: $ndk"
Write-Host "cmake: $cmake"
