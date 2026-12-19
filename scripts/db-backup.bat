@echo off
rem DB backup for Windows -- counterpart of scripts/db-backup.sh (macOS / WSL).
rem ASCII + CRLF only. Korean description: scripts/docs/05. db-backup.html
rem Real work: backend/app/cli.py (db-export / db-import). Crypto: backend/app/db_backup.py
rem The backup passphrase is read interactively; it is never taken as an argument.
setlocal
set "ROOT=%~dp0.."
set "PY=%ROOT%\backend\.venv-win\Scripts\python.exe"
set "SUB="

if not exist "%PY%" (
  >&2 echo Python venv not found: %PY%
  >&2 echo Create it from the repo root:
  >&2 echo   python -m venv backend\.venv-win
  >&2 echo   backend\.venv-win\Scripts\python -m pip install -r backend\requirements.txt
  exit /b 1
)

if "%~1"=="" goto usage_err
if /i "%~1"=="help" goto usage_ok
if /i "%~1"=="-h" goto usage_ok
if /i "%~1"=="--help" goto usage_ok
if /i "%~1"=="export" set "SUB=db-export"
if /i "%~1"=="import" set "SUB=db-import"
if not defined SUB (
  >&2 echo Unknown command: %~1
  >&2 echo.
  goto usage_err
)
if "%~2"=="" (
  >&2 echo Backup file is required.
  >&2 echo.
  goto usage_err
)
if not "%~3"=="" (
  >&2 echo Too many arguments.
  >&2 echo.
  goto usage_err
)

rem Resolve the file against the caller's directory BEFORE the cd below.
set "FILE=%~f2"

cd /d "%ROOT%\backend"
rem UTF-8 output like the other .bat files; otherwise redirected output is in the console code page.
set "PYTHONIOENCODING=utf-8"
"%PY%" -X utf8 -m app.cli %SUB% "%FILE%"
exit /b %ERRORLEVEL%

:usage_ok
call :print_usage
exit /b 0

:usage_err
call :print_usage 1>&2
exit /b 1

:print_usage
echo Usage: db-backup.bat ^<command^>
echo.
echo   export ^<file^>   Export DB and images into one passphrase-protected file.
echo                   Not inside the source or data folder.
echo   import ^<file^>   Restore from that file. Stop the server first.
echo                   Current data is kept as *.before-restore-^<time^>
echo   help            This help
echo.
echo Keys are not included. Back them up with keys.bat.
goto :eof
