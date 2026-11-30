# -*- coding: utf-8 -*-
"""用本地 Qwen2.5-VL 给画面生成中文描述（看得懂具体场景，不是大类标签）。

纯本地、不联网 API。参数经 11-25 实测定版：768宽 + max-tokens 256 +
--single-turn + -t 8，约 11 秒/张。

两个必须遵守的坑（否则读到假图/进程挂死）：
  1. llama-cli 交互模式跑完不退出 -> 必须 --single-turn
  2. 中文文件名经 shell 传参会乱码、模型读不到图 -> 抽帧存英文序号名，subprocess 传参
"""
import cv2, os, subprocess, tempfile
from pathlib import Path

ROOT = Path(__file__).parent
LLAMA = ROOT / "LLMLocal" / "llama-cli.exe"
MODEL = ROOT / "LLMLocal" / "Qwen2.5-VL-3B-Instruct-Q4_K_M.gguf"
MMPROJ = ROOT / "LLMLocal" / "mmproj-Qwen2.5-VL-3B-Q8_0.gguf"

PROMPT = ("用一句中文描述：这是什么地方，人正在做什么，"
          "有没有二维码、手机、食物、收银台。只答描述。")


def available():
    return LLAMA.exists() and MODEL.exists() and MMPROJ.exists()


def describe_frame(frame_bgr, width=768, max_tokens=256, timeout=120):
    """给一帧 OpenCV 图(BGR)生成中文描述。返回描述字符串。"""
    if not available():
        raise FileNotFoundError("VL 模型缺失：需要 llama-cli + Qwen2.5-VL-3B + mmproj")
    h, w = frame_bgr.shape[:2]
    small = cv2.resize(frame_bgr, (width, int(h * width / w)))
    with tempfile.TemporaryDirectory() as td:
        img = os.path.join(td, "frame.jpg")  # 英文名，避开中文路径乱码
        cv2.imwrite(img, small)
        cmd = [str(LLAMA), "-m", str(MODEL), "--mmproj", str(MMPROJ),
               "--image", img, "--image-max-tokens", str(max_tokens),
               "-p", PROMPT, "-n", "80", "--no-mmproj-auto",
               "-t", "8", "--single-turn"]
        r = subprocess.run(cmd, capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=timeout,
                           cwd=str(ROOT))
    out = r.stdout or ""
    lines = [l.strip() for l in out.splitlines()
             if any("\u4e00" <= c <= "\u9fff" for c in l)]
    return lines[-1] if lines else ""


def describe_video(video, frac=0.5):
    """取视频中段一帧生成描述。"""
    cap = cv2.VideoCapture(str(video))
    n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    cap.set(cv2.CAP_PROP_POS_FRAMES, int(n * frac))
    ok, fr = cap.read()
    cap.release()
    if not ok:
        return ""
    return describe_frame(fr)
