# -*- coding: utf-8 -*-
"""EDL 决策列表（Edit Decision List）：把"怎么剪"先写成人可读的 JSON，
渲染层只读它来剪。改剪辑不用重跑 AI / 重算规则，直接改 JSON 再渲。

设计（对齐 CSDN《AI自动剪辑工程化》《video-use》的 EDL 思想）：
  {
    "version": 1,
    "created": "2026-11-19 13:30",
    "params": {"orient":"horizontal","fps":30,"transition":0.5,...},
    "clips": [
      {"src":"vlog/clips/01.mp4", "in":0.0, "out":15.0,
       "reason":"素材1 / 场景检测2段 / 保留", "keep":true}
    ]
  }
改某段的 in/out 或把 keep 设 false，重渲就生效。

工作流：
  1) vlog_make 生成 EDL（--make-edl）→ 人改 JSON
  2) vlog_make 读 EDL 渲染（--from-edl <json>）→ 只按表剪，不再自己决策
"""
import json
import time
from pathlib import Path

ROOT = Path(__file__).parent
EDL_DIR = ROOT / "edl"


def new(params):
    return {"version": 1, "created": time.strftime("%Y-%m-%d %H:%M:%S"),
            "params": params, "clips": []}


def add(edl, src, start, end, reason="", keep=True):
    edl["clips"].append({"src": str(src), "in": round(float(start), 2),
                         "out": round(float(end), 2), "reason": reason, "keep": bool(keep)})


def save(edl, name=None):
    EDL_DIR.mkdir(exist_ok=True)
    name = name or ("edl_" + time.strftime("%Y%m%d_%H%M%S") + ".json")
    p = EDL_DIR / name
    p.write_text(json.dumps(edl, ensure_ascii=False, indent=2), encoding="utf-8")
    return p


def load(path):
    p = Path(path)
    if not p.is_absolute():
        p = (ROOT / p) if not p.exists() else p
    return json.loads(p.read_text(encoding="utf-8"))


def list_all():
    if not EDL_DIR.is_dir():
        return []
    return [{"name": p.name, "path": str(p), "clips": len(load(p)["clips"]),
             "time": time.strftime("%m-%d %H:%M", time.localtime(p.stat().st_mtime))}
            for p in sorted(EDL_DIR.glob("*.json"))]


def active_clips(edl):
    """只返回 keep=true 且区间有效的片段。"""
    out = []
    for c in edl["clips"]:
        if not c.get("keep", True):
            continue
        a, b = float(c["in"]), float(c["out"])
        if b - a < 0.2:
            continue
        out.append((c["src"], a, b, c.get("reason", "")))
    return out


def build_from_sources(sources, params, detect_scenes=True, max_clip=15):
    """从素材列表自动构表（vlog_make 调用）。每素材可取场景边界/时长上限切段。
    sources: [Path,...]；返回 edl dict。"""
    edl = new(params)
    for src in sources:
        try:
            from moviepy.editor import VideoFileClip
            v = VideoFileClip(str(src))
            dur = v.duration
            v.close()
        except Exception:
            dur = 0
        if dur <= 0:
            add(edl, src, 0, 0, "素材打不开，请检查", keep=False)
            continue
        # 场景边界作为候选切点（可选），再受 max_clip 上限约束
        ranges = []
        if detect_scenes:
            try:
                import media_probe
                ranges = media_probe.detect_scenes(str(src))
            except Exception:
                ranges = []
        if not ranges:
            ranges = [(0.0, dur)]
        for s, e in ranges:
            if max_clip > 0:
                cur = s
                while cur < e:
                    stop = min(cur + max_clip, e)
                    add(edl, src, cur, stop,
                        f"场景切点 {len(ranges)} 段 / 上限{max_clip}s")
                    cur = stop
            else:
                add(edl, src, s, e, f"场景切点 {len(ranges)} 段")
    return edl


if __name__ == "__main__":
    import sys
    if len(sys.argv) < 2:
        print(__doc__)
        print("现有 EDL:", list_all())
        sys.exit(0)
    cmd = sys.argv[1]
    if cmd == "list":
        for x in list_all():
            print(f"{x['name']}: {x['clips']}段 {x['time']}")
    elif cmd == "show":
        e = load(sys.argv[2])
        print(json.dumps(e, ensure_ascii=False, indent=2))
    elif cmd == "make":
        folder = sys.argv[2] if len(sys.argv) > 2 else "vlog/clips"
        # 路径写错时先检查再 iterdir，别让 FileNotFoundError 直接抛到前台（错误分类会变成 unknown）
        if not (ROOT / folder).is_dir():
            print(f"[X] 找不到素材文件夹: {folder}")
            sys.exit(1)
        files = sorted(p for p in (ROOT / folder).iterdir()
                       if p.suffix.lower() in {".mp4", ".mov", ".mkv", ".avi", ".webm", ".flv"})
        e = build_from_sources(files, {"folder": folder, "orient": "auto"})
        p = save(e)
        print(f"[OK] 已生成 {p} ({len(e['clips'])}段)；改 JSON 后重渲")
