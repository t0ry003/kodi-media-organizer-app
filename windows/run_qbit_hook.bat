@echo off
setlocal
cd /d %~dp0..

if exist "windows\dist\QbitMediaHook.exe" (
  windows\dist\QbitMediaHook.exe %*
) else if exist ".venv\Scripts\kodi-organize.exe" (
  .venv\Scripts\kodi-organize.exe %*
) else (
  where kodi-organize >nul 2>&1
  if not errorlevel 1 (
    kodi-organize %*
  ) else (
    uv run kodi-organize %*
  )
)

endlocal
