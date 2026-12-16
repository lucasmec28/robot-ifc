@echo off
setlocal
echo Feche o Revit antes de remover o RobotBarras do usuario atual.
"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%~dp0Instalar.ps1" -Remover
set "result=%errorlevel%"
echo.
pause
exit /b %result%
