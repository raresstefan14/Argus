@echo off
echo Registering background monitor as a scheduled task (runs silently at logon)...
schtasks /Create /TN "LocalCopilotMonitor" /TR "pythonw.exe "%~dp0background_monitor.py"" /SC ONLOGON /RL LIMITED /F
echo.
echo Done. It will start automatically next time you log in.
echo To test it right now instead of waiting for next login: pythonw.exe background_monitor.py
echo To remove it later: schtasks /Delete /TN "LocalCopilotMonitor" /F
pause
