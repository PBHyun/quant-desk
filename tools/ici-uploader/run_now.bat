@echo off
chcp 65001 >nul
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%USERPROFILE%\.quantdesk\ici_upload.ps1"
pause
