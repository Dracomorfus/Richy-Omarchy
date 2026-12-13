@echo off
setlocal EnableExtensions DisableDelayedExpansion
set "exchange=%~dp0"
set "casedir=%exchange:~0,-1%"
for %%D in ("%casedir%") do set "caseid=%%~nxD"
set "job=%LOCALAPPDATA%\Richy\UseTests\%caseid%"
if exist "%exchange%result.json" exit /b 0
if not exist "%job%" mkdir "%job%" || goto :setup_error
mkdir "%job%\.running" 2>nul || exit /b 3
set "ownslock=1"
if exist "%exchange%result.json" goto :complete
if exist "%exchange%blocked.txt" del "%exchange%blocked.txt"
>"%exchange%started.tmp" echo %caseid%
move /y "%exchange%started.tmp" "%exchange%started.txt" >nul
pushd "%job%" || goto :setup_error
for %%F in (AGENTS.md request.txt result-schema.json Richy.cmd) do copy /y "%exchange%%%F" "%%F" >nul || goto :setup_error
if exist "%exchange%fixture.txt" copy /y "%exchange%fixture.txt" "fixture.txt" >nul || goto :setup_error
set "cli="
for /f "delims=" %%P in ('where codex.exe 2^>nul') do if not defined cli set "cli=%%P"
if not defined cli for /f "usebackq delims=" %%P in (`powershell -NoProfile -Command "(Get-AppxPackage OpenAI.Codex).InstallLocation"`) do set "cli=%%P\app\resources\codex.exe"
if not exist "%cli%" goto :setup_error
"%cli%" exec --approve-for-me --skip-git-repo-check --output-schema result-schema.json -o answer.json - <request.txt >agent.log 2>&1
if errorlevel 1 goto :agent_error
if not exist answer.json goto :agent_error
copy /y answer.json "%exchange%result.tmp" >nul || goto :setup_error
move /y "%exchange%result.tmp" "%exchange%result.json" >nul || goto :setup_error
:complete
if defined ownslock rmdir "%job%\.running"
exit /b 0
:agent_error
>"%exchange%blocked.tmp" echo Windows Codex could not complete the case. Inspect agent.log in the guest case directory.
goto :blocked
:setup_error
>"%exchange%blocked.tmp" echo The Windows tester could not locate its signed-in Codex CLI or prepare the case workspace.
:blocked
move /y "%exchange%blocked.tmp" "%exchange%blocked.txt" >nul
if defined ownslock rmdir "%job%\.running"
exit /b 1
