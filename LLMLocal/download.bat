@echo off
chcp 65001 >nul
title Local LLM Setup
echo ============================================================
echo  Local LLM - download model (2.1GB)
echo  Uses local proxy 127.0.0.1:7897 if available.
echo ============================================================
echo.
if exist "qwen2.5-3b-q4_k_m.gguf" (
  echo Model already exists, skip.
  goto :done
)
echo Downloading Qwen2.5-3B-Instruct Q4_K_M ...
curl -L -x http://127.0.0.1:7897 -o qwen2.5-3b-q4_k_m.gguf "https://huggingface.co/Qwen/Qwen2.5-3B-Instruct-GGUF/resolve/main/qwen2.5-3b-instruct-q4_k_m.gguf"
if errorlevel 1 (
  echo Proxy failed, retry direct...
  curl -L -o qwen2.5-3b-q4_k_m.gguf "https://huggingface.co/Qwen/Qwen2.5-3B-Instruct-GGUF/resolve/main/qwen2.5-3b-instruct-q4_k_m.gguf"
)
:done
echo.
echo Done. File should be ~2.1GB.
pause
