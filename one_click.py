# -*- coding: utf-8 -*-
"""新手模式·一键出片：素材丢进固定投料口，自动检测方向做成片。

不需要大模型、不联网、不用填路径、不用选横竖屏、不用碰滑块。
客户只要做一件事：把视频文件放进「投料口」文件夹。

用法: python one_click.py [投料口文件夹]
默认投料口: 投料口/
输出: vlog/vlog_final.mp4（工作台现有归档链路会把它存进成片库）
"""
import sys
import subprocess
from pathlib import Path

ROOT = Path(__file__).parent
PY = ROOT / ".venv/Scripts/python.exe"
INBOX = ROOT / "投料口"
VIDEO_EXT = {".mp4", ".mov", ".avi", ".mkv", ".flv", ".webm", ".m4v"}


def list_inbox(folder):
    """列出投料口里的视频（含子文件夹，按修改时间排）。"""
    folder = Path(folder)
    if not folder.is_dir():
        return []
    items = [p for p in folder.rglob("*")
             if p.is_file() and p.suffix.lower() in VIDEO_EXT and p.stat().st_size > 100000]
    items.sort(key=lambda p: p.stat().st_mtime)
    return items


def detect_orientation(media):
    """按多数素材方向定输出：宽>高=横屏。采样最多 8 段（避免全扫慢），平票时看第一段。
    以前只看第一段——混着横竖素材时，第一段是竖就把后面横屏全硬裁，画面变形。"""
    try:
        import env_boot  # noqa
        from moviepy.editor import VideoFileClip
        h = v = 0
        first_h = None
        for p in media[:8]:
            try:
                clip = VideoFileClip(str(p))
                w, hh = clip.size
                clip.close()
                is_h = w > hh
                if first_h is None:
                    first_h = is_h
                if is_h:
                    h += 1
                else:
                    v += 1
            except Exception:
                continue
        if h == 0 and v == 0:
            return "vertical"
        if h > v:
            return "horizontal"
        if v > h:
            return "vertical"
        return "horizontal" if first_h else "vertical"   # 平票看第一段
    except Exception:
        return "vertical"


def main():
    folder = Path(sys.argv[1]) if len(sys.argv) > 1 else INBOX
    inbox = list_inbox(folder)
    if not inbox:
        print(f"[X] 投料口里没有视频：{folder}")
        print("    把要剪的视频文件（mp4/mov/avi 等）复制进去，再点一次出片。")
        return 1
    print(f"[1/3] 找到 {len(inbox)} 段素材：", flush=True)
    for p in inbox:
        print(f"   - {p.name} ({p.stat().st_size/1024/1024:.1f}MB)", flush=True)

    orient = detect_orientation(inbox)
    label = "横屏 16:9" if orient == "horizontal" else "竖屏 9:16"
    print(f"[2/3] 自动识别为{label}（按多数素材方向判定）", flush=True)

    # vlog_make 接受一个文件夹；投料口可能有子文件夹，用 WB_RECURSE 让它也递归扫，
    # 和上面的 rglob 保持一致（否则认出素材却报"没有视频"，上游旧片还在就假成功）。
    print(f"[3/3] 开始剪辑（保留原声 + BGM + 转场 + 响度统一）...", flush=True)
    cmd = [str(PY), str(ROOT / "vlog_make.py"), str(folder),
           "vlog_final.mp4", orient]
    print("$ " + " ".join(str(x) for x in cmd), flush=True)
    import os, shutil, time
    env = os.environ.copy()
    env["WB_RECURSE"] = "1"   # 子文件夹素材也要能出片
    # 剪辑前的 mtime：产物必须比它新，否则是上一次的旧片（防"成功但没新片"）
    final = ROOT / "vlog" / "vlog_final.mp4"
    horiz = ROOT / "vlog" / "vlog_final_horizontal.mp4"
    before = {p: (p.stat().st_mtime if p.exists() else None) for p in (final, horiz)}
    t0 = time.time()
    try:
        r = subprocess.run(cmd, cwd=str(ROOT), env=env, timeout=3600)
    except Exception as e:
        print(f"[X] 剪辑失败: {e}", flush=True)
        return 1
    if r.returncode != 0:
        print(f"[X] 剪辑失败（返回码 {r.returncode}），没有新成片", flush=True)
        return 1
    # 横屏产物叫 vlog_final_horizontal.mp4，归一到 vlog_final.mp4，
    # 让工作台现有归档链路只认一个文件（新手模式不区分横竖命名）。
    fresh = lambda p: p.exists() and p.stat().st_size > 100000 and (
        before[p] is None or p.stat().st_mtime > before[p])
    if orient == "horizontal":
        if not fresh(horiz):
            print("[X] 横屏成片没有重新生成，判定失败", flush=True)
            return 1
        shutil.copy2(str(horiz), str(final))
    if not fresh(final):
        print("[X] 没找到本次生成的成片，判定失败", flush=True)
        return 1
    # 品牌 logo：客户在「品牌设置」里设了就自动叠加（原地覆盖）
    import brand_logo
    b = brand_logo.brand_cfg()
    if b.get("enabled") and b.get("logo"):
        print("[品牌] 叠加客户 logo...", flush=True)
        try:
            brand_logo.run(str(final))
            print("[品牌] logo 已叠加", flush=True)
        except Exception as e:
            print(f"[品牌] logo 叠加失败（成片不受影响）: {e}", flush=True)
    print(f"[OK] {final.name}（耗时 {time.time()-t0:.0f}s）", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
