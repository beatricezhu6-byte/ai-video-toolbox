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
    # 切点已由本工具自己控制（smart_cut.py）：只在句末标点切、合并<3s碎段、
    # 吸附场景边界，不再用 autocut 包内部会被动词前下刀的切点。
    # 想微调就在 .md 里取消勾选对应句再重切。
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

    # 3) 剪切：不用 autocut 内部切点（会在动词前下刀/切出碎段），改用自己的语义切点
    print("[3/3] Cutting (smart_cut: 句末标点切点 / 合并<3s碎段 / 场景吸附)...")
    r = subprocess.run([
        py, str(Path(__file__).parent / "smart_cut.py"), video, srt, md, out,
    ])
    if r.returncode != 0:
        print("[X] Cut failed.")
        return r.returncode

    print("[OK] Output:", out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
