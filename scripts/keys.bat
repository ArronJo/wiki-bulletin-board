@echo off
rem Server keys for Windows -- create / export / import. Counterpart of scripts/keys.sh (Linux / macOS / WSL).
rem ASCII + CRLF only. Korean description: scripts/docs/06. keys.html
rem Messages (usage, errors) are printed by scripts/lib/keys_usage.py -- shared with keys.sh; Korean text must not live in a .bat.
rem Real work: create = backend/app/keygen.py, export/import = backend/app/cli.py (crypto: backend/app/key_backup.py)
rem Key folder comes from backend/app/config.py (conf/keys.env WIKI_KEY_DIR) -- this file never hardcodes it.
rem The backup passphrase is read interactively; it is never taken as an argument.
setlocal
set "ROOT=%~dp0.."
set "PY=%ROOT%\backend\.venv-win\Scripts\python.exe"
set "MSG=%ROOT%\scripts\lib\keys_usage.py"
set "WIKI_PROG=keys.bat"
set "PYTHONIOENCODING=utf-8"
set "SUB="

rem Without the venv there is no Python to print Korean text, so this one message stays English.
if not exist "%PY%" (
  >&2 echo Python venv not found: %PY%
  >&2 echo Build first: scripts\build.bat
  exit /b 1
)

if "%~1"=="" goto usage_err
if /i "%~1"=="help" goto usage_ok
if /i "%~1"=="-h" goto usage_ok
if /i "%~1"=="--help" goto usage_ok
if /i "%~1"=="create" goto create
if /i "%~1"=="export" set "SUB=keys-export"
if /i "%~1"=="import" set "SUB=keys-import"
if not defined SUB (
  "%PY%" -X utf8 "%MSG%" unknown "%~1"
  exit /b 1
)
if "%~2"=="" (
  "%PY%" -X utf8 "%MSG%" nofile
  exit /b 1
)

rem Resolve the file against the caller's directory BEFORE the cd below --
rem %~f2 expands when the line runs, so after a cd it would point into backend\.
set "FILE=%~f2"

cd /d "%ROOT%\backend"
"%PY%" -X utf8 -m app.cli %SUB% "%FILE%" %3 %4
exit /b %ERRORLEVEL%

rem Kinds are plain words (all audit pepper secret collab tls), at most six.
:create
cd /d "%ROOT%\backend"
"%PY%" -X utf8 -m app.keygen create %2 %3 %4 %5 %6 %7
exit /b %ERRORLEVEL%

:usage_ok
"%PY%" -X utf8 "%MSG%" usage
exit /b 0

:usage_err
"%PY%" -X utf8 "%MSG%" missing
exit /b 1
