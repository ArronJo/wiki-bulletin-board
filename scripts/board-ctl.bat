@echo off
rem Wiki server control for Windows (no WSL) -- counterpart of scripts/board-ctl.sh (Linux / macOS / WSL).
rem ASCII + CRLF only. Real work: scripts/lib/board_ctl_win.py. Korean notes: docs/05 (run).
rem Same commands and WIKI_* variables as board-ctl.sh: start [dev] | stop | restart [dev] | status | tail [lines] | help
setlocal
set "ROOT=%~dp0.."
set "PY=%ROOT%\backend\.venv-win\Scripts\python.exe"

if not exist "%PY%" (
  >&2 echo Python venv not found: %PY%
  >&2 echo Build first: scripts\build.bat
  exit /b 1
)
set "PYTHONIOENCODING=utf-8"
"%PY%" -X utf8 "%ROOT%\scripts\lib\board_ctl_win.py" %*
exit /b %ERRORLEVEL%
