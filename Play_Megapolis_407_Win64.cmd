@echo off
setlocal
pushd "%~dp0"
if errorlevel 1 exit /b 1
pwsh.exe -NoLogo -NoProfile -File "rebuild\windows_host\preview.ps1" -Play %*
set "result=%errorlevel%"
popd
if not "%result%"=="0" pause
exit /b %result%
