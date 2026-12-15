@echo off
rem RavCom Flasher - writes the node SD card and flashes the ESP32 modems (asks for administrator rights).
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -Command "Start-Process powershell -Verb RunAs -ArgumentList '-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File \"%~dp0ravcom_flasher.ps1\"'"
