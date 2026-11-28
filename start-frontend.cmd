@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0traffic-audit-frontend"
call npm.cmd run dev -- --host 127.0.0.1
if errorlevel 1 pause
