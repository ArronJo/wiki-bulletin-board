@echo off
rem Install + build for Windows (no WSL) -- counterpart of scripts/build.sh (Linux / macOS / WSL).
rem ASCII + CRLF only. Real work: scripts/lib/build_win.py. Korean notes: docs/04 (install and build).
rem Picks a Python >= 3.12 by asking its real version (a Microsoft Store stub named python does nothing).
rem Order: %WIKI_PYTHON% -> py -3 -> python
setlocal
set "ROOT=%~dp0.."
set "PYEXE="

if not defined WIKI_PYTHON goto try_py
call :try "%WIKI_PYTHON%"
if defined PYEXE goto found
>&2 echo [build] WIKI_PYTHON is not Python 3.12 or newer: %WIKI_PYTHON%
exit /b 1

:try_py
for /f "delims=" %%P in ('py -3 -c "import sys; print(sys.executable)" 2^>nul') do call :try "%%P"
if defined PYEXE goto found
for /f "delims=" %%P in ('python -c "import sys; print(sys.executable)" 2^>nul') do call :try "%%P"
if defined PYEXE goto found
>&2 echo [build] Python 3.12 or newer not found.
>&2 echo [build] Install it from https://www.python.org/ or set WIKI_PYTHON=C:\path\to\python.exe
exit /b 1

:found
set "PYTHONIOENCODING=utf-8"
"%PYEXE%" -X utf8 "%ROOT%\scripts\lib\build_win.py" %*
exit /b %ERRORLEVEL%

rem ---- :try <python.exe> -- sets PYEXE when that interpreter is 3.12 or newer
:try
if not exist "%~1" goto :eof
"%~1" -c "import sys; sys.exit(0 if sys.version_info >= (3, 12) else 1)" >nul 2>&1
if errorlevel 1 goto :eof
set "PYEXE=%~1"
goto :eof
