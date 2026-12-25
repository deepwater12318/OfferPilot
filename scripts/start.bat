@echo off
REM OfferPilot Windows launcher: delegates startup checks and services to start.ps1
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0start.ps1"
REM Pause on non-zero exit code so the user can inspect error output
if errorlevel 1 pause
