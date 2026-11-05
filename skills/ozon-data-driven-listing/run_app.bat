@echo off
setlocal
cd /d "%~dp0"
set "PYTHON_BIN="

rem Known managed runtimes first. The Microsoft Store stub under WindowsApps is
rem not a real interpreter: `python --version` there exits 9009 with no output,
rem so every candidate is verified before it is accepted.

call :try_python "%USERPROFILE%\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe"
if not defined PYTHON_BIN call :try_python "%LOCALAPPDATA%\Programs\Python\Python314\python.exe"
if not defined PYTHON_BIN call :try_python "%LOCALAPPDATA%\Programs\Python\Python313\python.exe"
if not defined PYTHON_BIN call :try_python "%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
if not defined PYTHON_BIN call :try_python "%LOCALAPPDATA%\Programs\Python\Python311\python.exe"
if not defined PYTHON_BIN call :try_python "C:\Python313\python.exe"
if not defined PYTHON_BIN call :try_python "C:\Python312\python.exe"
if not defined PYTHON_BIN call :try_python "C:\Python311\python.exe"

rem Fall back to PATH, still verifying each hit.
if not defined PYTHON_BIN for /f "delims=" %%R in ('where python 2^>nul') do if not defined PYTHON_BIN call :try_python "%%R"
if not defined PYTHON_BIN for /f "delims=" %%R in ('where python3 2^>nul') do if not defined PYTHON_BIN call :try_python "%%R"
if not defined PYTHON_BIN for /f "delims=" %%R in ('where py 2^>nul') do if not defined PYTHON_BIN call :try_python "%%R"

if not defined PYTHON_BIN (
  echo Python 3 not found. Install Python 3, or set PYTHON_BIN and run:
  echo   "%%PYTHON_BIN%%" app\server.py
  exit /b 1
)

if "%~1"=="--check" (
  "%PYTHON_BIN%" --version >nul || exit /b 1
  echo Python ready
  exit /b 0
)

echo Using %PYTHON_BIN%
"%PYTHON_BIN%" app\server.py
exit /b 0

:try_python
if "%~1"=="" exit /b 1
echo %~1 | findstr /i /c:"WindowsApps" >nul && exit /b 1
if not exist "%~1" exit /b 1
"%~1" --version >nul 2>nul || exit /b 1
set "PYTHON_BIN=%~1"
exit /b 0
