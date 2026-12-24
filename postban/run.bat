@echo off
cd /d "%~dp0"
python -m pip install -q requests pystray "Pillow>=11,<12" || (pause & exit /b 1)
start "" pythonw launch.pyw
