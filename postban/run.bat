@echo off
cd /d "%~dp0"
python -m pip install -q requests pystray "Pillow>=11,<12" "ddddocr>=1.5,<2" || (pause & exit /b 1)
start "" pythonw postban.pyw
