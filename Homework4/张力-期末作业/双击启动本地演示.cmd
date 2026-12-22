@echo off
cd /d "%~dp0"
powershell.exe -NoProfile -ExecutionPolicy Bypass -Command "$s=(Get-ChildItem -LiteralPath (Get-Location).Path -Filter 'start-local.ps1' -Recurse | Select-Object -First 1).FullName; if(-not $s){throw 'start-local.ps1 not found'}; & $s %*"
if errorlevel 1 pause
