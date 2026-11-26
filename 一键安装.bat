@echo off
chcp 65001 >nul
title AI Video Toolbox - One Click Setup
echo ============================================================
echo  AI Video Toolbox - One Click Setup
echo ============================================================
echo.

REM ---- 1. find Python 3.11 ----
set "PY="
where py >nul 2>&1
if not errorlevel 1 (
  py -3.11 -c "import sys" >nul 2>&1
  if not errorlevel 1 set "PY=py -3.11"
)
if "%PY%"=="" (
  where python >nul 2>&1
  if not errorlevel 1 (
    python -c "import sys;assert sys.version_info[:2]==(3,11)" >nul 2>&1
    if not errorlevel 1 set "PY=python"
  )
)
if "%PY%"=="" (
  echo [X] Python 3.11 not found.
  echo     Install Python 3.11 from https://www.python.org/downloads/
  echo     Check "Add Python to PATH" during install.
  pause
  exit /b 1
)
echo [1/4] Python found: %PY%

REM ---- 2. create venv ----
if not exist ".venv\Scripts\python.exe" (
  echo [2/4] Creating virtual environment...
  %PY% -m venv .venv
) else (
  echo [2/4] venv already exists, skip.
)

REM ---- 3. install deps via mirror ----
echo [3/4] Installing dependencies (Tsinghua mirror)...
".venv\Scripts\python.exe" -m pip install --upgrade pip -i https://pypi.tuna.tsinghua.edu.cn/simple
".venv\Scripts\python.exe" -m pip install -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple
if errorlevel 1 (
  echo [!] Mirror failed, retry with default PyPI...
  ".venv\Scripts\python.exe" -m pip install -r requirements.txt
)

REM ---- 4. download ffmpeg with libass ----
echo [4/4] Downloading ffmpeg (libass) ...
if not exist "ffmpeg_libass.exe" (
  call fetch_ffmpeg.bat
) else (
  echo      ffmpeg_libass.exe already exists, skip.
)

echo.
echo [Done] Running environment check...
".venv\Scripts\python.exe" check_env.py
echo.
echo [Done] Running built-in regression tests...
".venv\Scripts\python.exe" _test_kwcut.py
".venv\Scripts\python.exe" test_qc_script.py
echo.
echo Setup finished. Double click "启动工作台.vbs" to start.
pause
