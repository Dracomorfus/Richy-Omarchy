@echo off
setlocal EnableExtensions DisableDelayedExpansion
set "richy_case=%~1"
powershell -NoProfile -Command "$id=[Guid]::Empty; if (-not [Guid]::TryParseExact($env:richy_case,'D',[ref]$id)) {exit 2}"
if errorlevel 1 exit /b 2
set "inbox=%~dp0"
rem A guest-side receipt also refreshes the SMB client's cached inbox listing.
>"%inbox%%richy_case%.accepted" echo %richy_case%
if errorlevel 1 exit /b 2
for /l %%N in (1,1,8) do (
 if exist "%inbox%%richy_case%\test.cmd" goto :dispatch
 timeout /t 1 /nobreak >nul
)
>"%inbox%%richy_case%.unavailable" echo Windows could not open the staged case on the shared drive.
exit /b 2
:dispatch
if exist "%inbox%%richy_case%.unavailable" del "%inbox%%richy_case%.unavailable"
call "%inbox%%richy_case%\test.cmd"
exit /b %errorlevel%
