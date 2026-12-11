@echo off
cd /d "%~dp0"
set PYTHONPATH=%~dp0
set PYTHONDONTWRITEBYTECODE=1
"%~dp0.venv\Scripts\python.exe" -B -m ecg_estacion.main
