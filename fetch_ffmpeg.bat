@echo off
echo Downloading FFmpeg (with libass) for subtitle burning...
echo.
curl -L -o ffmpeg.zip "https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip"
if errorlevel 1 (
  echo Download failed. Get it manually from https://www.gyan.dev/ffmpeg/builds/
  pause
  exit /b 1
)
echo Extracting...
powershell -Command "Expand-Archive -Force -Path ffmpeg.zip -DestinationPath ffmpeg_tmp"
for /d %%D in (ffmpeg_tmp\ffmpeg-*) do copy /Y "%%D\bin\ffmpeg.exe" "ffmpeg_libass.exe" >nul
if exist ffmpeg_libass.exe (
  echo Done: ffmpeg_libass.exe is ready.
) else (
  echo Extract failed. Please copy bin\ffmpeg.exe manually and rename to ffmpeg_libass.exe
)
pause
