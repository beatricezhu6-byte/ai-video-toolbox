"""一键字幕精剪：转录 -> 自动全选句子 -> 剪切出片。
用户只需拖入一个视频，全程无需手动编辑 .md。
"""
import sys
import re
import subprocess
from pathlib import Path

MODEL = "small"   # 中文识别效果好；首次会下载约 460MB，之后离线


def main():
    if len(sys.argv) < 2:
        print("Usage: simple_cut.py <video_file>")
        return 1

    video = sys.argv[1]
    p = Path(video)
    if not p.exists():
        print("[X] File not found:", video)
        return 1

    base = p.with_suffix("")
    srt = str(base) + ".srt"
    md = str(base) + ".md"
    out = str(base) + "_cut.mp4"
    py = sys.executable

    # 1) 转录（已有字幕则跳过）
    if not Path(md).exists():
        print("[1/3] Transcribing (first run downloads model)...")
        r = subprocess.run([
            py, "-m", "autocut", "-t", video,
            "--whisper-model", MODEL, "--lang", "zh",
            "--device", "cpu", "--vad", "0",
        ])
        if r.returncode != 0:
            print("[X] Transcribe failed.")
            return r.returncode
    else:
        print("[1/3] Subtitle exists, skip transcribing.")

    if not Path(md).exists():
        print("[X] No subtitle generated.")
        return 1

    # 2) 自动勾选：done 行 + 所有句子
    # 切点规则由 autocut 包内部决定，本工具无法改它的最小片段时长。
    # 已知限制（按《自动剪辑总是乱剪》帖子的标准）：可能切出<3秒碎段、或在动词前下刀。
    # 若成片出现碎段，用工作台的"手动剪辑"模式在 .md 里取消勾选对应句再重切。
    text = Path(md).read_text(encoding="utf-8")
    text = text.replace(
        "- [ ] <-- Mark if you are done editing.",
        "- [x] <-- Mark if you are done editing.",
    )
    text = re.sub(r"- \[ \] (\[\d+)", r"- [x] \1", text)
    Path(md).write_text(text, encoding="utf-8")

    if "- [x] [" not in text:
        print("[X] No speech detected, nothing to cut.")
        return 1
    print("[2/3] Sentences selected.")

    # 3) 剪切
    print("[3/3] Cutting...")
    r = subprocess.run([
        py, "-m", "autocut", "-c", video, srt, md, "--force",
    ])
    if r.returncode != 0:
        print("[X] Cut failed.")
        return r.returncode

    print("[OK] Output:", out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
