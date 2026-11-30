# -*- coding: utf-8 -*-
"""素材库：只读聚合素材、画面标签、去重标记、命中次数和项目时间线。

不改任何素材文件，只在工作台界面把散落的信息集中展示，
让客户不用翻文件夹就能看清"有哪些素材、各是什么画面、哪段重复、被哪条片用过"。
"""
import json
from pathlib import Path

ROOT = Path(__file__).parent
CLIPS = ROOT / "vlog" / "clips"
PROJ = ROOT / "projects"
VIDEO_EXT = {".mp4", ".mov", ".mkv", ".avi", ".webm", ".flv"}


def _usage():
    """统计每个素材被哪几条片用过：读 projects/*镜头表.json 里的 clip 字段。"""
    used = {}
    for p in PROJ.glob("*镜头表.json"):
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
            shots = data.get("shots", []) if isinstance(data, dict) else []
            for s in shots:
                clip = s.get("clip") or s.get("file")
                if clip:
                    used.setdefault(clip, []).append(data.get("video") or p.stem.replace("_镜头表", ""))
        except Exception:
            continue
    return used


def folders():
    """按素材文件夹聚合：每段素材带画面标签、描述、重复标记、被用次数。"""
    used = _usage()
    out = []
    if not CLIPS.is_dir():
        return out
    for d in sorted(CLIPS.iterdir()):
        if not d.is_dir():
            continue
        videos = sorted(p for p in d.iterdir() if p.suffix.lower() in VIDEO_EXT)
        if not videos:
            continue
        idx_path = d / ".vision_index.json"
        idx = {}
        if idx_path.is_file():
            try:
                idx = json.loads(idx_path.read_text(encoding="utf-8"))
            except Exception:
                idx = {}
        items = {it.get("file"): it for it in idx.get("items", [])}
        dups = set()
        for pair in idx.get("duplicates", []):
            if isinstance(pair, dict):
                if pair.get("a"):
                    dups.add(pair["a"])
                if pair.get("b"):
                    dups.add(pair["b"])
        clips = []
        for p in videos:
            it = items.get(p.name, {})
            clips.append({
                "file": p.name,
                "mb": round(p.stat().st_size / 1048576, 1),
                "tag": it.get("category_cn") or "未识别",
                "desc": it.get("desc", ""),
                "dup": p.name in dups,
                "used": sorted(set(used.get(p.name, []))),
            })
        out.append({
            "name": d.name,
            "count": len(clips),
            "indexed": bool(idx),
            "clips": clips,
        })
    return out


def timeline(limit=60):
    """项目时间线：每条成片的输入/决策/成片，附镜头表是否归档。"""
    try:
        import project_log
        rows = project_log.read_all(limit=limit)
    except Exception:
        rows = []
    out = []
    for r in rows:
        archive = r.get("archive", "")
        shot = PROJ / (archive.replace(".mp4", "") + "_镜头表.json")
        out.append({
            "time": r.get("time", ""),
            "archive": archive,
            "task": r.get("task", ""),
            "folder": r.get("folder", ""),
            "topic": r.get("topic", ""),
            "brand": (r.get("brand") or {}).get("name", ""),
            "shots": shot.is_file(),
        })
    return out


def summary():
    fs = folders()
    all_clips = [c for f in fs for c in f["clips"]]
    return {
        "folders": fs,
        "timeline": timeline(),
        "stats": {
            "folders": len(fs),
            "clips": len(all_clips),
            "indexed": sum(1 for f in fs if f["indexed"]),
            "dups": sum(1 for c in all_clips if c["dup"]),
            "used": sum(1 for c in all_clips if c["used"]),
            "projects": len(timeline()),
        },
    }


if __name__ == "__main__":
    s = summary()
    print(json.dumps(s["stats"], ensure_ascii=False, indent=2))
