@echo off
REM Crée G29Mapper.exe dans le dossier dist\
pip install -r requirements.txt pyinstaller
pyinstaller --onefile --noconsole --name G29Mapper --collect-all vgamepad run.py
echo.
echo Termine : dist\G29Mapper.exe
pause
