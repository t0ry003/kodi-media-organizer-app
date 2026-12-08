@echo off
setlocal
cd /d %~dp0..

if exist "windows\dist\KodiMediaOrganizer.exe" (
  windows\dist\KodiMediaOrganizer.exe %*
) else if exist ".venv\Scripts\kodi-tui.exe" (
  .venv\Scripts\kodi-tui.exe %*
) else (
  where kodi-tui >nul 2>&1
  if not errorlevel 1 (
    kodi-tui %*
  ) else (
    uv run kodi-tui %*
  )
)

endlocal
