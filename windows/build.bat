@echo off
setlocal
cd /d %~dp0..

echo ================================================
echo Kodi Media Organizer - Windows Build (v2.0.0)
echo ================================================

echo [1/4] Syncing uv environment (Python 3.15+)...
uv sync
if errorlevel 1 goto :fail

echo [2/4] Installing PyInstaller in venv...
uv pip install pyinstaller>=6.10.0
if errorlevel 1 goto :fail

if exist windows\build rmdir /s /q windows\build
if exist windows\dist rmdir /s /q windows\dist

echo [3/4] Building KodiMediaOrganizer.exe (Dark Slate TUI)...
.venv\Scripts\python.exe -m PyInstaller --noconfirm --clean --onefile ^
  --icon "assets\icon.ico" ^
  --distpath "windows\dist" --workpath "windows\build" --specpath "windows\build" ^
  --name "KodiMediaOrganizer" windows\launch_tui.py
if errorlevel 1 goto :fail

echo [4/4] Building QbitMediaHook.exe (qBittorrent Hook)...
.venv\Scripts\python.exe -m PyInstaller --noconfirm --clean --onefile ^
  --icon "assets\icon.ico" ^
  --distpath "windows\dist" --workpath "windows\build" --specpath "windows\build" ^
  --name "QbitMediaHook" windows\launch_hook.py
if errorlevel 1 goto :fail

echo.
echo Build complete!
echo   TUI:  %cd%\windows\dist\KodiMediaOrganizer.exe
echo   Hook: %cd%\windows\dist\QbitMediaHook.exe
goto :end

:fail
echo.
echo Build failed.
exit /b 1

:end
endlocal
