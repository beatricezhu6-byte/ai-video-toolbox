@echo off
title AI Video Toolbox
cd /d "%~dp0"
set "PY=%~dp0.venv\Scripts\python.exe"
set "PATH=%~dp0.venv\Scripts;%PATH%"

:MENU
cls
echo.
echo  ============================================
echo         AI Video Toolbox
echo  ============================================
echo.
echo    9  WORKBENCH  visual UI - open in browser  (RECOMMENDED)
echo.
echo    6  VLOG mode   clips -^> video (vertical/horizontal) + BGM + transition
echo    1  Remove silence      auto-editor
echo    2  Cut by subtitle     ONE-CLICK
echo    3  Cut by subtitle     manual edit
echo    5  MIX CUT   script + footage = video with voice-over
echo    4  Open help (HTML)
echo    0  Exit
echo.
set /p choice=  Choose (9/6/1/2/3/5/4/0):

if "%choice%"=="9" goto WB
if "%choice%"=="6" goto VLOG
if "%choice%"=="1" goto AE
if "%choice%"=="2" goto AC1
if "%choice%"=="3" goto ACM
if "%choice%"=="5" goto MIX
if "%choice%"=="4" goto HELP
if "%choice%"=="0" exit /b
goto MENU

:WB
cls
echo  === Visual Workbench ===
echo  Starting local server at http://127.0.0.1:8765 ...
start /B "" "%PY%" workbench.py
timeout /t 2 /nobreak >nul
start "" "http://127.0.0.1:8765"
echo.
echo  Workbench running in background. Browser opened.
echo  To stop: Task Manager - end the python.exe using port 8765
echo.
pause
goto MENU

:VLOG
cls
echo  === VLOG mode: clips -^> video ===
echo.
echo  Setup:
echo    Put video clips in:  vlog\clips\
echo    Optional BGM:        vlog\bgm.mp3
echo  Auto: sort by shoot time, keep original audio, add BGM + transitions
echo.
set /p "orient=  Orientation (v=vertical 9:16 / h=horizontal 16:9, default v): "
if "%orient%"=="" set "orient=v"
if /i "%orient%"=="h" set "arg=horizontal"
if /i "%orient%"=="v" set "arg=vertical"
if /i "%orient%"=="heng" set "arg=horizontal"
if /i "%orient%"=="shu" set "arg=vertical"
if not defined arg set "arg=vertical"
echo.
echo  Working...
"%PY%" vlog_make.py "%~dp0vlog\clips" "vlog_final.mp4" %arg%
echo.
echo  Output: vlog\vlog_final.mp4  (or _horizontal.mp4)
set "arg="
pause
goto MENU

:AE
cls
echo  === auto-editor: remove silence ===
echo.
echo  Drag a video file into this window, press Enter
echo.
set /p "ae_video=  Video path: "
set "ae_video=%ae_video:"=%"
if "%ae_video%"=="" goto MENU
echo.
echo  Processing, please wait...
"%PY%" -m auto_editor "%ae_video%" --margin 0.2s
echo.
echo  Done. Output in same folder, suffix _ALTERED
echo.
pause
goto MENU

:AC1
cls
echo  === autocut: ONE-CLICK cut by subtitle ===
echo.
echo  Drag a video into this window, press Enter.
echo  It will transcribe and cut automatically.
echo  (first run downloads a speech model, ~460MB)
echo.
set /p "v=  Video path: "
set "v=%v:"=%"
if "%v%"=="" goto MENU
echo.
echo  Working, please wait...
"%PY%" simple_cut.py "%v%"
echo.
echo  Done. Output file: _cut.mp4
pause
goto MENU

:ACM
cls
echo  === autocut: MANUAL cut by subtitle ===
echo.
echo  Step 1: drag a video into this window, press Enter
echo.
set /p "ac_video=  Video path: "
set "ac_video=%ac_video:"=%"
if "%ac_video%"=="" goto MENU
echo.
echo  Transcribing (first run downloads model)...
"%PY%" -m autocut -t "%ac_video%" --whisper-model small --lang zh --device cpu --vad 0
echo.
echo  Generated .srt and .md files.
echo  Step 2: open the .md in Notepad, do TWO things:
echo    1) Change "- [ ]" to "- [x]" for sentences to KEEP
echo    2) Also change first line "- [ ] -- Mark if you are done editing" to "- [x]"
echo       (if step 2 not checked, NO output!)
echo  Step 3: come back, enter video path to cut.
echo.
set /p "ac_cut=  Video path again (0 = menu): "
set "ac_cut=%ac_cut:"=%"
if "%ac_cut%"=="0" goto MENU
for %%F in ("%ac_cut%") do set "ac_base=%%~dpnF"
"%PY%" -m autocut -c "%ac_cut%" "%ac_base%.srt" "%ac_base%.md"
echo.
echo  Done. Output _cut.mp4
pause
goto MENU

:MIX
cls
echo  === MIX CUT: script + footage = video ===
echo.
echo  Setup (one time):
echo    Put script lines in:  mixcut\script.txt   (one paragraph per line)
echo    Put your video clips in:  mixcut\clips\
echo.
echo  Mode: shunxu = by order (line N uses clip N)
echo        zhineng = smart match by filename keywords
echo.
set /p "mm=  Mode (shunxu/zhineng, default shunxu): "
if "%mm%"=="" set "mm=shunxu"
echo.
echo  Working (TTS needs internet, free)...
"%PY%" mix_cut.py "%~dp0mixcut\script.txt" "%~dp0mixcut\clips" %mm%
echo.
echo  Output: mixcut\script_final.mp4
pause
goto MENU

:HELP
start "" "%~dp0help.html"
goto MENU
