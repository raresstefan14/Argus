@echo off
echo Installing PyInstaller...
python -m pip install pyinstaller --quiet

echo Building LocalCopilot.exe...
pyinstaller --onefile --console --name LocalCopilot chat.py

echo.
echo Done! Find it in: dist\LocalCopilot.exe
echo You can copy just that one .exe file and run it anywhere ^(Ollama still needs to be installed separately on the target machine^).
pause
