@echo off
setlocal EnableExtensions DisableDelayedExpansion
set "cli="
for /f "delims=" %%P in ('where codex.exe 2^>nul') do if not defined cli set "cli=%%P"
if not defined cli for /f "usebackq delims=" %%P in (`powershell -NoProfile -Command "(Get-AppxPackage OpenAI.Codex).InstallLocation"`) do if exist "%%P\app\resources\codex.exe" set "cli=%%P\app\resources\codex.exe"
if not defined cli (
  echo Install Codex for Windows and sign in, then run this check again.
  exit /b 1
)
"%cli%" login status
if errorlevel 1 exit /b 1
call "%~dp0Richy.cmd" windows >nul
if errorlevel 1 exit /b 1
echo Windows UI Automation and Codex login are available. Run the Explorer test from Omarchy.
exit /b 0
