@echo off
echo Downloading GPT-SoVITS v2pro package (8GB) via proxy...
curl -L -x http://127.0.0.1:7897 -o GPT-SoVITS-v2pro.7z "https://huggingface.co/lj1995/GPT-SoVITS-windows-package/resolve/main/GPT-SoVITS-v2pro-20250604.7z"
echo Done. Extract the 7z here, then run go-webui.bat
pause
