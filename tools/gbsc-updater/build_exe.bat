@echo off
rem Gera o GBSC-Updater.exe (precisa de Python 3 e: pip install pyinstaller esptool pillow)
python -m PyInstaller --onefile --windowed --name GBSC-Updater --icon icones\gbsc.ico --add-data "firmware;firmware" --add-data "icones;icones" --collect-all esptool --collect-all serial gbsc_updater.py
echo.
echo Pronto: dist\GBSC-Updater.exe
pause
