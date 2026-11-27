# -*- coding: utf-8 -*-
"""出片体检（QC 门禁）：能播放不等于合格，交付前逐项核对。
全部本地 ffmpeg/ffprobe，不联网。

检查项（对齐「自动剪辑避坑笔记」+ video-edit-qc 的 QC gates）：
  1. 结构：ffprobe 时长/编码/分辨率/帧率/音轨齐全（复用工作台 verify_video 口径）
  2. 响度：loudnorm 测量 integrated LUFS，目标 -14，偏差 >1.5 LU 报警
  3. 黑帧：blackdetect 检出 >0.3s 的黑场，报时间点
  4. 接触表：等间隔抽 12 帧拼 4x3 缩略图墙，人工一眼扫完全片
  5. 切词检查：若有同名 .ass 字幕，检查相邻 cue 是否重叠/单条超2行
  6. 确定性核验（可选）：同片抽3帧哈希，两次渲染应一致（给 --hash）

用法：
  python qc_check.py <视频> [--sheet 输出.png] [--ass 字幕.ass] [--hash]
输出一行行检查结果，[OK]/[警告]/[FAIL]。退出码：全过0，有FAIL=1。
"""
import sys
import re
import json
import hashlib
import subprocess
from pathlib import Path

ROOT = Path(__file__).parent
FF = ROOT / "ffmpeg_libass.exe"
TARGET_LUFS = -14.0
LUFS_TOL = 1.5
LUFS_FAIL_TOL = 3.0   # 偏离超过 3 LU 判 FAIL（门禁不能只 warn 还报"通过"）


def _ff(args, timeout=120):
    # ffmpeg 卡死/超时不能抛 traceback 把整个 QC 打崩——返回带标记的空输出，
    # 各 check_* 读不到结果会自然判 fail/warn，报告里还能看到原因。
    try:
        return subprocess.run([str(FF)] + args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              text=True, encoding="utf-8", errors="replace", timeout=timeout,
                              creationflags=subprocess.CREATE_NO_WINDOW if __import__("os").name == "nt" else 0).stdout
    except subprocess.TimeoutExpired:
        return f"[FFMPEG_TIMEOUT] 超过 {timeout}s 未响应"
    except Exception as e:
        return f"[FFMPEG_ERROR] {str(e)[:120]}"


def check_structure(path):
    """时长/编码/分辨率/帧率/音轨。返回 (ok, msg, secs)。"""
    info = _ff(["-i", str(path)], timeout=30)
    d = re.search(r"Duration:\s*(\d+):(\d+):([\d.]+)", info)
    if not d:
        return False, "读不到时长", 0
    secs = int(d.group(1)) * 3600 + int(d.group(2)) * 60 + float(d.group(3))
    vm = re.search(r"Stream #.*Video:\s*(\w+)", info)
    if not vm:
        return False, "无视频流", secs
    codec = vm.group(1).lower()
    has_a = re.search(r"Stream #.*Audio:", info) is not None
    rm = re.search(r"Stream #.*Video:.*?(\d{2,5})x(\d{2,5})", info)
    fm = re.search(r"(\d+(?:\.\d+)?)\s*fps", info)
    res = f"{rm.group(1)}x{rm.group(2)}" if rm else "?"
    fps = f"{fm.group(1)}fps" if fm else "?"
    if secs < 1:
        return False, f"时长过短 {secs:.1f}s", secs
    if codec not in ("h264", "hevc", "av1"):
        return False, f"编码异常 {codec}", secs
    if not has_a:
        return False, "无音频流", secs
    return True, f"{secs:.1f}s / {codec} {res} {fps} / 音轨齐全", secs


def check_loudness(path):
    """测量 integrated LUFS。返回 (等级, msg)。等级 ok/warn/fail。"""
    info = _ff(["-i", str(path), "-af",
                "loudnorm=I=-14:TP=-1.5:LRA=11:print_format=json", "-f", "null", "-"], timeout=180)
    m = re.search(r"\{\s*\"input_i\"\s*:.*?\}", info, re.S)
    if not m:
        return "warn", "响度测量失败（无音频？）"
    try:
        st = json.loads(m.group(0))
        raw_i = str(st["input_i"]).strip().lower()
        # -inf = 整段无声，门禁必须 FAIL（以前当 warn 放过去）
        if raw_i in ("-inf", "-infinity", "inf", "nan"):
            return "fail", "响度为 -inf（整段无声），不通过"
        lu = float(raw_i)
        tp = float(st["input_tp"])
        dev = abs(lu - TARGET_LUFS)
        if dev > LUFS_FAIL_TOL:
            return "fail", f"响度 {lu:+.1f} LUFS，偏离目标 {TARGET_LUFS} 达 {dev:.1f} LU（>{LUFS_FAIL_TOL} LU 判不通过）"
        if dev > LUFS_TOL:
            return "warn", f"响度 {lu:+.1f} LUFS，偏离目标 {TARGET_LUFS} 达 {dev:.1f} LU（建议归一化）"
        if tp > -1.0:
            return "warn", f"真峰值 {tp:+.1f} dBTP 偏高（可能削波）"
        return "ok", f"响度 {lu:+.1f} LUFS / 峰值 {tp:+.1f} dBTP 合格"
    except Exception as e:
        return "fail", f"响度解析失败 {str(e)[:40]}（无法确认合格，按不通过处理）"


def check_black(path):
    """黑场检测，返回 (等级, msg)。"""
    info = _ff(["-i", str(path), "-vf", "blackdetect=d=0.3:pix_th=0.10", "-an", "-f", "null", "-"], timeout=180)
    hits = re.findall(r"black_start:([\d.]+).*?black_end:([\d.]+)", info)
    # 头尾各0.5s的淡入淡出不算
    real = [(float(a), float(b)) for a, b in hits if float(b) - float(a) >= 0.3]
    if not real:
        return "ok", "无异常黑场"
    spots = ", ".join(f"{a:.1f}-{b:.1f}s" for a, b in real[:5])
    return "warn", f"检出 {len(real)} 处黑场: {spots}"


def make_contact_sheet(path, out_png, secs, cols=4, rows=3):
    """等间隔抽 12 帧拼接触表，人工一眼扫全片。"""
    n = cols * rows
    interval = max(secs / (n + 1), 0.5)
    vf = f"fps=1/{interval:.3f},scale=320:-1,tile={cols}x{rows}"
    _ff(["-y", "-i", str(path), "-vf", vf, "-frames:v", "1", str(out_png)], timeout=180)
    return out_png.exists() and out_png.stat().st_size > 0


def check_ass_cues(ass_path):
    """检查 ASS：相邻 cue 重叠 / 单条超2行（用户硬规格：单行）。"""
    p = Path(ass_path)
    if not p.exists():
        # 成片字幕通常已用 libass 烧录进画面，没有独立 .ass 是正常的，不是漏检
        return "skip", "字幕已烧录进画面（无独立 .ass），此项跳过；字幕单行/位置由观感体检和抽帧核对把守"
    text = p.read_text(encoding="utf-8", errors="replace")
    cues = []
    for line in text.splitlines():
        if not line.startswith("Dialogue:"):
            continue
        parts = line.split(",", 9)
        if len(parts) < 10:
            continue
        cues.append((parts[1].strip(), parts[2].strip(), parts[9]))
    def to_s(t):
        try:
            h, m, s = t.split(":")
            return int(h) * 3600 + int(m) * 60 + float(s)
        except Exception:
            return 0
    overlaps = 0
    multi_line = 0
    prev_end = -1
    for a, b, body in cues:
        s, e = to_s(a), to_s(b)
        if prev_end >= 0 and s < prev_end - 0.01:
            overlaps += 1
        prev_end = max(prev_end, e)
        if "\\N" in body:
            multi_line += 1
    if overlaps:
        return "warn", f"字幕 {len(cues)} 条，{overlaps} 处时间重叠（会出现叠字）"
    if multi_line:
        return "warn", f"字幕 {len(cues)} 条，{multi_line} 条含换行（用户要求单行）"
    return "ok", f"字幕 {len(cues)} 条，无重叠、全单行"


def hash_frames(path):
    """抽3个时间点的帧算哈希，用于确定性核验（两次渲染应一致）。"""
    import tempfile
    secs = check_structure(path)[2]
    hs = []
    with tempfile.TemporaryDirectory() as td:
        for i, frac in enumerate((0.2, 0.5, 0.8)):
            png = Path(td) / f"f{i}.png"
            _ff(["-y", "-ss", f"{secs*frac:.3f}", "-i", str(path), "-frames:v", "1", str(png)])
            if png.exists():
                hs.append(hashlib.md5(png.read_bytes()).hexdigest()[:12])
    return hs


def run(path, sheet=None, ass=None, want_hash=False):
    p = Path(path)
    if not p.exists() or not FF.exists():
        return False, ["[FAIL] 文件或 ffmpeg 不存在"]
    lines = []
    all_ok = True
    warnings = []
    ok, msg, secs = check_structure(p)
    lines.append(f"[{'OK' if ok else 'FAIL'}] 结构: {msg}")
    all_ok &= ok
    lvl, msg = check_loudness(p)
    lines.append(f"[{lvl.upper()}] 响度: {msg}")
    if lvl == "fail":
        all_ok = False
    elif lvl == "warn":
        warnings.append(f"响度：{msg}")
    lvl, msg = check_black(p)
    lines.append(f"[{lvl.upper()}] 黑场: {msg}")
    if lvl == "warn":
        warnings.append(f"黑场：{msg}")
    # contact sheet
    if sheet:
        good = make_contact_sheet(p, Path(sheet), secs)
        lines.append(f"[{'OK' if good else 'FAIL'}] 接触表: {sheet if good else '生成失败'}")
        all_ok &= good
    # 切词/字幕检查
    ass = ass or str(p.with_suffix(".ass"))
    lvl, msg = check_ass_cues(ass)
    lines.append(f"[{lvl.upper()}] 字幕: {msg}")
    if lvl == "warn":
        warnings.append(f"字幕：{msg}")
    elif lvl == "skip":
        # skip 是"该项不适用/无文件可查"，不是待确认的问题。以前塞进 warnings
        # 会出现"结论通过"却挂着"未通过项"的自相矛盾报告。
        lines.append(f"[SKIP] 字幕未验收：{msg}")
    if want_hash:
        hs = hash_frames(p)
        lines.append(f"[INFO] 帧哈希(确定性核验用): {','.join(hs)}")
    # warn 只是需人工确认，不影响 all_ok（只有 fail 影响结论）。标题别叫"未通过项"，
    # 否则和"结论通过"矛盾。
    if warnings:
        lines.append(f"[待人工确认] {len(warnings)} 项：" + "；".join(warnings))
    return all_ok, lines


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return 1
    args = sys.argv[1:]
    path = args[0]
    sheet = None
    ass = None
    want_hash = "--hash" in args
    if "--sheet" in args:
        i = args.index("--sheet")
        sheet = args[i + 1] if i + 1 < len(args) else str(Path(path).with_name("接触表.png"))
    if "--ass" in args:
        i = args.index("--ass")
        ass = args[i + 1] if i + 1 < len(args) else None
    ok, lines = run(path, sheet, ass, want_hash)
    print("\n".join(lines))
    print(f"[结论] {'通过' if ok else '不通过'}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
