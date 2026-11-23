# -*- coding: utf-8 -*-
"""项目沉淀：每条成片记录输入与决策，方便回溯和复用。

存在 projects/项目记录.jsonl，一行一条，追加写不覆盖。
记录：时间 / 成片名 / 任务类型 / 主题 / 素材 / 品牌 / 配置快照。
成片库通过 /api/history 读它，客户能看每条片当初是怎么做出来的。
"""
import json
import time
from pathlib import Path

ROOT = Path(__file__).parent
LOG = ROOT / "projects" / "项目记录.jsonl"


def append(archive_name, task_name, folder=None, topic=None, params=None):
    """追加一条成片记录。失败不影响出片（best effort）。"""
    try:
        import config_store
        cfg = config_store.load()
        brand = cfg.get("brand", {})
        rec = {
            "time": time.strftime("%Y-%m-%d %H:%M:%S"),
            "archive": archive_name,
            "task": task_name,
            "folder": folder or "",
            "topic": topic or "",
            "params": params or {},
            "brand": {
                "enabled": bool(brand.get("enabled")),
                "name": brand.get("name", ""),
                "color": brand.get("color", ""),
                "logo": brand.get("logo", ""),
            },
        }
        LOG.parent.mkdir(parents=True, exist_ok=True)
        with LOG.open("a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        return True
    except Exception:
        return False


def read_all(limit=100):
    """读最近 N 条，新的在前。"""
    if not LOG.exists():
        return []
    try:
        lines = [l for l in LOG.read_text(encoding="utf-8").splitlines() if l.strip()]
        out = []
        for l in lines[-limit:]:
            try:
                out.append(json.loads(l))
            except Exception:
                continue
        return list(reversed(out))
    except Exception:
        return []


def for_archive(name):
    """按成片名找记录。"""
    return [r for r in read_all(limit=1000) if r.get("archive") == name]


if __name__ == "__main__":
    print(json.dumps(read_all(), ensure_ascii=False, indent=2))
