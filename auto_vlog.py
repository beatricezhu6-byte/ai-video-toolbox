# -*- coding: utf-8 -*-
"""一条龙：素材 -> 本地AI写文案 -> 解说成片（方向随素材）。全程不联网。
用法: python auto_vlog.py [素材文件夹] [主题]
默认素材 vlog/clips，主题用本地模型自由发挥。
"""
import sys
import subprocess
import time
from pathlib import Path

ROOT = Path(__file__).parent
PY = ROOT / ".venv/Scripts/python.exe"


def run(script, args, timeout=1800):
    cmd = [str(PY), str(ROOT / script)] + args
    print(f"\n$ {script} {' '.join(args)}", flush=True)
    r = subprocess.run(cmd, cwd=str(ROOT), timeout=timeout)
    return r.returncode


def main():
    folder = sys.argv[1] if len(sys.argv) > 1 else "vlog/clips"
    topic = sys.argv[2] if len(sys.argv) > 2 else "一段日常vlog"
    script_file = ROOT / "mixcut/script.txt"

    print("=" * 50, flush=True)
    print("一条龙：本地AI写文案 + 出片（横竖随素材，不联网）", flush=True)
    print(f"素材: {folder} / 主题: {topic}", flush=True)
    print("=" * 50, flush=True)

    # 第1步：本地模型写文案 -> mixcut/script.txt
    print("\n【第1步/2】本地AI根据素材写文案...", flush=True)
    rc = run("local_writer.py", [folder, topic, "4"])
    if rc != 0 or not script_file.exists():
        print("[X] 写文案失败，停止", flush=True)
        return 1

    # 第2步：用这份文案 + 同批素材 -> 成片（横竖由素材自动定）
    ts = time.strftime("%Y%m%d_%H%M%S")
    out_name = f"AI解说_{ts}.mp4"
    print(f"\n【第2步/2】用文案做成片（方向随素材）-> {out_name}", flush=True)
    rc = run("vlog_talk.py", [folder, str(script_file), out_name])
    if rc != 0:
        print("[X] 出片失败", flush=True)
        return 1

    out = ROOT / "projects" / out_name
    print(f"\n[OK] 一条龙完成: {out}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
