# -*- coding: utf-8 -*-
"""一条龙：素材 -> 本地AI写文案 -> 解说成片（方向随素材）。全程不联网。
用法: python auto_vlog.py [素材文件夹] [主题] [--resume]

--resume 断点续跑：素材和主题没变就跳过已完成的步骤。
  · 文案没变 → 跳过写文案，直接用上次的
  · 成片已出且输入没变 → 直接复用，秒回
输入一变（换了素材/改了主题）自动重跑对应步骤，不用手动清缓存。
"""
import sys
import subprocess
import time
from pathlib import Path

ROOT = Path(__file__).parent
PY = ROOT / ".venv/Scripts/python.exe"

try:
    import resume_store as rs
except Exception:
    rs = None


def run(script, args, timeout=1800):
    cmd = [str(PY), str(ROOT / script)] + args
    print(f"\n$ {script} {' '.join(args)}", flush=True)
    r = subprocess.run(cmd, cwd=str(ROOT), timeout=timeout)
    return r.returncode


def main():
    folder = sys.argv[1] if len(sys.argv) > 1 else "vlog/clips"
    topic = sys.argv[2] if len(sys.argv) > 2 else "一段日常vlog"
    resume = "--resume" in sys.argv
    script_file = ROOT / "mixcut/script.txt"
    key = "auto_vlog"

    print("=" * 50, flush=True)
    print("一条龙：本地AI写文案 + 出片（横竖随素材，不联网）", flush=True)
    print(f"素材: {folder} / 主题: {topic} / 续跑: {'开' if resume else '关'}", flush=True)
    print("=" * 50, flush=True)

    sig = rs.sig_sources(folder, topic) if rs else None

    # 第1步：本地模型写文案 -> mixcut/script.txt
    reuse_script = bool(resume and rs and rs.can_reuse(key, "script", script_file, sig))
    if reuse_script:
        print("\n【第1步/2】素材+主题没变，跳过写文案（复用已生成的）", flush=True)
    else:
        print("\n【第1步/2】本地AI根据素材写文案...", flush=True)
        rc = run("local_writer.py", [folder, topic, "4"])
        if rc != 0 or not script_file.exists():
            print("[X] 写文案失败，停止", flush=True)
            return 1
        if rs:
            rs.mark(key, "script", script_file, sig)
    print("  文案:", flush=True)
    for ln in script_file.read_text(encoding="utf-8").splitlines()[:6]:
        print("   ", ln, flush=True)

    # 第2步：用这份文案 + 同批素材 -> 成片（横竖由素材自动定）
    if resume:
        # 续跑用固定名（按输入签名），才能判断"成片已出过、输入没变"并复用
        out_name = f"AI解说_续跑_{sig}.mp4"
        reuse_video = bool(rs and rs.can_reuse(key, "video", ROOT / "projects" / out_name, sig))
    else:
        ts = time.strftime("%Y%m%d_%H%M%S")
        out_name = f"AI解说_{ts}.mp4"
        reuse_video = False

    out = ROOT / "projects" / out_name
    if reuse_video:
        print(f"\n【第2步/2】成片已存在且输入没变，直接复用 -> {out_name}", flush=True)
    else:
        print(f"\n【第2步/2】用文案做成片（方向随素材）-> {out_name}", flush=True)
        rc = run("vlog_talk.py", [folder, str(script_file), out_name])
        if rc != 0 or not out.exists():
            print("[X] 出片失败", flush=True)
            return 1
        if rs and resume:
            rs.mark(key, "video", out, sig)

    print(f"\n[OK] 一条龙完成: {out}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
