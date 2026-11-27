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


def _rewrite(transform):
    """逐行改写记录（rename/remove 共用）。失败 best effort，不影响主操作。
    保留原文件行尾风格（CRLF/LF），改个名不悄悄换掉整个文件的格式。"""
    if not LOG.exists():
        return
    raw = LOG.read_bytes()
    eol = "\r\n" if b"\r\n" in raw else "\n"
    lines = [l for l in raw.decode("utf-8").splitlines() if l.strip()]
    out = []
    for l in lines:
        try:
            rec = json.loads(l)
        except Exception:
            out.append(l)   # 坏行原样保留，不丢用户数据
            continue
        r = transform(rec)
        if r is not None:
            out.append(json.dumps(r, ensure_ascii=False))
    with LOG.open("w", encoding="utf-8", newline="") as f:
        f.write(eol.join(out) + (eol if out else ""))


def rename_archive(old, new):
    """成片改名后同步记录里的 archive 名，保持"看记录"对得上。"""
    def t(rec):
        if rec.get("archive") == old:
            rec["archive"] = new
        return rec
    _rewrite(t)


def remove_archive(name):
    """成片删除后移除对应记录，避免"看记录"指向不存在的片。"""
    _rewrite(lambda rec: None if rec.get("archive") == name else rec)


if __name__ == "__main__":
    print(json.dumps(read_all(), ensure_ascii=False, indent=2))
