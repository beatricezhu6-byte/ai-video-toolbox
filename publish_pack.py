# -*- coding: utf-8 -*-
"""发布素材包：一条成片 -> 多平台规格 + 封面 + 文案，一次出齐。

对齐调研里 AutoClip（10k star）的「发布素材包」：每条成片配封面/标题/简介/话题/ZIP。
纯本地 ffmpeg，不联网。

输出规格：
  9:16   1080x1920  抖音/小红书/Reels/Shorts（横屏片加模糊背景填充，不裁掉画面）
  16:9   1920x1080  B站/YouTube
  1:1    1080x1080  朋友圈/信息流
  封面   从片中抽3帧（1/4、1/2、3/4 处）供选
  文案   标题/简介/话题 txt（从文件名+字幕内容生成，无AI也能用）

用法：
  python publish_pack.py <成片.mp4> [输出文件夹] [--ass 字幕.ass]
"""
import sys
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).parent
FF = ROOT / "ffmpeg_libass.exe"

SPECS = {
    "9x16":  (1080, 1920),
    "16x9":  (1920, 1080),
    "1x1":   (1080, 1080),
}


def _ff(args, timeout=300):
    return subprocess.run([str(FF)] + args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          text=True, encoding="utf-8", errors="replace", timeout=timeout,
                          creationflags=subprocess.CREATE_NO_WINDOW if __import__("os").name == "nt" else 0)


def probe_size(path):
    info = _ff(["-i", str(path)], timeout=30).stdout
    m = re.search(r"Stream #.*Video:.*?(\d{2,5})x(\d{2,5})", info)
    return (int(m.group(1)), int(m.group(2))) if m else (1920, 1080)


def export_spec(src, out, w, h, blur_bg=True):
    """导出指定规格。横竖比不一致时用模糊放大背景填充（不裁画面、不留黑边）。"""
    sw, sh = probe_size(src)
    src_ar, dst_ar = sw / sh, w / h
    if abs(src_ar - dst_ar) < 0.02:
        vf = f"scale={w}:{h}:force_original_aspect_ratio=decrease,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2"
        r = _ff(["-y", "-i", str(src), "-vf", vf, "-c:v", "libx264", "-pix_fmt", "yuv420p",
                 "-crf", "20", "-preset", "medium", "-c:a", "aac", "-b:a", "192k",
                 "-movflags", "+faststart", "-shortest", str(out)])
        return out.exists() and out.stat().st_size > 0, r.stdout[-200:]
    # 比例不一致：模糊铺底 + 原画等比居中（横转竖/竖转横/转方通用，不裁画面）
    graph = (f"[0:v]scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},"
             f"boxblur=20:2[bg];[0:v]scale={w}:{h}:force_original_aspect_ratio=decrease[fg];"
             f"[bg][fg]overlay=(W-w)/2:(H-h)/2[outv]")
    r = _ff(["-y", "-i", str(src), "-filter_complex", graph,
             "-map", "[outv]", "-map", "0:a?", "-c:v", "libx264", "-pix_fmt", "yuv420p",
             "-crf", "20", "-preset", "medium", "-c:a", "aac", "-b:a", "192k",
             "-movflags", "+faststart", "-shortest", str(out)])
    return out.exists() and out.stat().st_size > 0, r.stdout[-200:]


def extract_covers(src, out_dir, secs):
    """抽3个时间点的封面帧。"""
    covers = []
    for i, frac in enumerate((0.25, 0.5, 0.75)):
        p = out_dir / f"封面_{i+1}_{int(secs*frac)}s.png"
        _ff(["-y", "-ss", f"{secs*frac:.3f}", "-i", str(src), "-frames:v", "1", str(p)])
        if p.exists() and p.stat().st_size > 0:
            covers.append(p.name)
    return covers


def ass_plain_text(ass_path):
    """从 ASS 提取纯文本（去样式标签），供生成文案用。"""
    p = Path(ass_path)
    if not p.exists():
        return ""
    text = []
    for line in p.read_text(encoding="utf-8", errors="replace").splitlines():
        if not line.startswith("Dialogue:"):
            continue
        body = line.split(",", 9)[-1] if len(line.split(",", 9)) >= 10 else ""
        body = re.sub(r"\{[^}]*\}", "", body).replace("\\N", "").strip()
        if body:
            text.append(body)
    return "".join(text)


def make_copy(src, out_dir, ass_path, specs):
    """生成标题/简介/话题 txt。要点来自字幕纯文本或文件名。"""
    stem = src.stem
    # 去掉常见机器后缀
    topic = re.sub(r"_(final|竖|横|成片|cut|smartcut).*$", "", stem) or "精彩视频"
    points = ass_plain_text(ass_path) if ass_path else ""
    title = f"{topic} | 精彩片段"
    desc = points[:200] if points else f"分享一段关于「{topic}」的短视频。"
    tags = " ".join("#" + t for t in [topic, "短视频", "精彩片段", "日常"])
    p = out_dir / "文案.txt"
    p.write_text(f"标题：{title}\n\n简介：{desc}\n\n话题：{tags}\n\n规格：{', '.join(specs)}\n", encoding="utf-8")
    return p.name


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return 1
    args = sys.argv[1:]
    src = Path(args[0])
    if not src.exists() or not FF.exists():
        print("[X] 成片或 ffmpeg 不存在")
        return 1
    # 先把 --ass 的值摘出来，再把剩余的非选项参数当位置参数。
    # 以前 rest 只过滤 -- 开头的项，--ass 的值（一个 .ass 路径）会被当成 out_dir 位置参数。
    ass = None
    positional = []
    skip = False
    for idx, a in enumerate(args):
        if skip:
            skip = False
            continue
        if a == "--ass":
            ass = args[idx + 1] if idx + 1 < len(args) else None
            skip = True
            continue
        if not a.startswith("--"):
            positional.append(a)
    rest = positional
    out_dir = Path(rest[1]) if len(rest) > 1 else src.with_name(src.stem + "_发布包")
    out_dir.mkdir(parents=True, exist_ok=True)

    # 时长
    info = _ff(["-i", str(src)], timeout=30).stdout
    dm = re.search(r"Duration:\s*(\d+):(\d+):([\d.]+)", info)
    secs = int(dm.group(1)) * 3600 + int(dm.group(2)) * 60 + float(dm.group(3)) if dm else 30

    print(f"发布素材包: {src.name} ({secs:.1f}s) -> {out_dir.name}")
    made = []
    for name, (w, h) in SPECS.items():
        out = out_dir / f"{src.stem}_{name}.mp4"
        ok, msg = export_spec(src, out, w, h)
        print(f"  [{'OK' if ok else 'FAIL'}] {name} {w}x{h}: {out.name}" + ("" if ok else f" {msg[-80:]}"))
        if ok:
            made.append(out.name)
    covers = extract_covers(src, out_dir, secs)
    print(f"  [OK] 封面 {len(covers)} 张: {', '.join(covers)}")
    copy = make_copy(src, out_dir, ass, made)
    print(f"  [OK] 文案: {copy}")

    # ZIP 打包：只打本次生成的文件。以前扫整个 out_dir，上次留下的旧 mp4 也被打进包，
    # 客户拿到一堆不是这次的素材；"w" 模式已经是重建覆盖，问题在于打包了目录旧文件。
    import zipfile
    zpath = out_dir.with_name(out_dir.name + ".zip")
    with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as z:
        for name in made:
            f = out_dir / name
            if f.is_file():
                z.write(f, f.name)
        if ass and Path(ass).is_file():
            z.write(ass, Path(ass).name)
    print(f"[OK] 发布包完成: {out_dir} / ZIP {zpath.name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
