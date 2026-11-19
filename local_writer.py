# -*- coding: utf-8 -*-
"""本地写文案：素材信息 -> 本地小模型(Qwen) 写解说 + 自动标关键词。
全程离线，不连任何 API。需要 LLMLocal 下的 llama-cli.exe 和 gguf 模型。
用法: python local_writer.py [素材文件夹] [主题] [段数]
输出: mixcut/script.txt（带 #场景 和【关键词】，直接可给文案成片用）
"""
import sys
import os
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).parent
LLAMA = ROOT / "LLMLocal/llama-completion.exe"   # 纯补全模式，输出干净
MODEL = ROOT / "LLMLocal/qwen2.5-3b-q4_k_m.gguf"
DEFAULT_TOPIC = "一段日常vlog"

# 简单素材线索：文件名 + 时长（用 ffprobe/ffmpeg 拿，失败则只给文件名）
VIDEO_EXT = {".mp4", ".mov", ".mkv", ".avi", ".webm", ".flv"}


def read_desc(folder):
    """过渡功能：读素材说明.txt 的「序号 | 画面描述」。有就用，没有返回空。
    等以后有真实素材/视觉模型，删掉这个文件即可自动回到看图猜测模式。"""
    f = Path(folder) / "素材说明.txt"
    if not f.exists():
        return []
    out = []
    for ln in f.read_text(encoding="utf-8").splitlines():
        ln = ln.strip()
        if not ln or ln.startswith("#") or "|" not in ln:
            continue
        desc = ln.split("|", 1)[1].strip()
        if desc:
            out.append(desc)
    return out


def clip_info(folder):
    """返回素材线索列表，顺序必须和视频文件排序一致（文案才能对号入座）。"""
    files = sorted(p for p in Path(folder).iterdir() if p.suffix.lower() in VIDEO_EXT) if Path(folder).is_dir() else []
    descs = read_desc(folder)
    out = []
    for i, p in enumerate(files):
        if i < len(descs):                       # 优先用人工写好的真实画面说明
            out.append(descs[i])
            continue
        dur = ""
        try:
            import vlog_make
            r = subprocess.run([vlog_make.get_ffmpeg(), "-i", str(p)],
                               stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=15)
            m = re.search(r"Duration: (\d+:\d+:\d+\.\d+)", r.stderr.decode("utf-8", "replace"))
            if m:
                dur = m.group(1)
        except Exception:
            pass
        name = re.sub(r"^\d+[_.\-]?", "", p.stem)
        out.append(f"{name}" + (f"（{dur}）" if dur else ""))
    if descs:
        print(f"[用素材说明] 读到 {len(descs)} 段真实画面描述，文案按顺序对号入座")
    return out


def build_prompt(lines, topic, n):
    """lines 的先后顺序 = 视频片段的先后顺序，必须严格对应。"""
    numbered = "\n".join(f"第{i+1}段：{s}" for i, s in enumerate(lines)) if lines else "第1段：生活片段"
    return (
        "给vlog写解说词，一共" + str(n) + "句，每句单独一行。\n"
        "【最重要】第1句必须写第1段画面，第2句必须写第2段画面，以此类推，一句对一段，绝不许打乱顺序或串段。\n"
        "每句15到25个字，口语化有画面感；每句挑一个最重要的完整词用【】包住；只输出句子，不要编号和解释。\n"
        "例子（第1段写晨光，第2段写老街）：\n"
        "清晨的【阳光】洒满窗台，新的一天开始了。\n"
        "走在这条【老街】上，时光仿佛慢了下来。\n"
        "主题：" + topic + "\n"
        "各段画面（按视频先后顺序）：\n" + numbered + "\n"
        "解说词（严格按上面顺序，一行一段）：\n"
    )


def build_one_prompt(desc, topic):
    """只喂一段画面，只让写一句——模型看不到别的段，物理上无法串段。"""
    return (
        "给vlog写一句解说词，只写这一句。\n"
        "这句要描述下面这个画面，别提画面里没有的东西。\n"
        "20到28个字，口语化有画面感；挑一个最重要的完整词用【】包住。\n"
        "只输出这一句本身，不要编号、不要解释。\n"
        "例子：清晨的【阳光】洒满窗台，新的一天开始了。\n"
        "主题：" + topic + "\n"
        "这段画面：" + desc + "\n"
        "解说词：\n"
    )


def call_local_llm(prompt, timeout=600):
    if not LLAMA.exists() or not MODEL.exists():
        raise FileNotFoundError("本地模型缺失，请先运行 LLMLocal/download.bat 下载")
    cmd = [
        str(LLAMA), "-m", str(MODEL), "-p", prompt,
        "-no-cnv", "--no-display-prompt", "--simple-io",
        "-n", "500", "-t", "4",
        "--temp", "0.7", "--top-p", "0.9", "-s", "42", "--no-warmup",
    ]
    env = os.environ.copy()
    r = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                       text=True, encoding="utf-8", errors="replace",
                       timeout=timeout, cwd=str(LLAMA.parent), env=env)
    return r.stdout


def parse_lines(text, want=4):
    """把模型输出切成 want 句。保留模型自带的【关键词】，不自己乱加。"""
    text = re.sub(r"\[end of text\]", "", text)
    # 按换行先切；若只有一段，再按句号/感叹号切
    parts = [p.strip() for p in text.splitlines() if p.strip()]
    if len(parts) < want:
        merged = "".join(parts)
        parts = [s.strip() + ("。" if s.strip() and s.strip()[-1] not in "。！？" else "")
                 for s in re.split(r"(?<=[。！？])", merged) if s.strip()]
    out = []
    for s in parts:
        s = s.strip('"').strip("'").strip()
        s = re.sub(r"^\d+[.、)]\s*", "", s)
        if not re.search(r"[\u4e00-\u9fa5]", s):
            continue
        if any(k in s for k in ("llama", "prompt", "token", "eval", "build", "Loading")):
            continue
        # 兜底：模型没标【】时，取一个完整词（优先名词性2字词）标红
        if "【" not in s:
            body = re.sub(r"[。！？，、；：]", "", s)
            # 从后往前找第一个2-3字中文词组（避开虚词）
            words = re.findall(r"[\u4e00-\u9fa5]{2,3}", body)
            stop = {"我们", "你们", "他们", "这个", "那个", "还有", "就是", "一个", "没有",
                    "可以", "已经", "自己", "这里", "那里", "什么", "这样", "那样", "因为",
                    "所以", "但是", "然后", "而且", "一直", "真的", "很多", "开始", "时候"}
            pick = next((w for w in reversed(words) if w not in stop), None)
            if pick and pick in s:
                s = s.replace(pick, "【" + pick + "】", 1)
        # 只保留前 want 句
        out.append(s)
        if len(out) >= want:
            break
    return out


def main():
    folder = sys.argv[1] if len(sys.argv) > 1 else "vlog/clips"
    topic = sys.argv[2] if len(sys.argv) > 2 else DEFAULT_TOPIC
    n = int(sys.argv[3]) if len(sys.argv) > 3 else 4
    lines = clip_info(ROOT / folder)
    print(f"素材 {len(lines)} 段: {lines}")
    print(f"主题: {topic} / 段数: {n}")
    # 逐段单独生成：每段只喂它自己的画面说明，模型看不到别的段，无法串段
    result = []
    for i, desc in enumerate(lines[:n]):
        print(f"  第{i+1}/{n}段写文案...", flush=True)
        try:
            text = call_local_llm(build_one_prompt(desc, topic))
            one = parse_lines(text, want=1)
            result.append(one[0] if one else desc)   # 解析失败就用原始说明兜底
        except Exception as e:
            print(f"  [第{i+1}段生成失败，用画面说明兜底] {str(e)[:50]}")
            result.append(desc)
    if not result:
        print("[X] 没解析出文案")
        return 1
    # 取场景：优先 settings.json
    import config_store
    scene = config_store.get("subtitle", "scene", "通用")
    style = config_store.get("subtitle", "style", "karaoke")
    out = "#场景=" + scene + "\n#玩法=" + style + "\n" + "\n".join(result) + "\n"
    target = ROOT / "mixcut/script.txt"
    # 覆盖前先备份旧文案到 _tmp，测试跑不会丢正式文案
    if target.exists():
        import time
        bdir = ROOT / "_tmp"
        bdir.mkdir(exist_ok=True)
        backup = bdir / ("script_backup_" + time.strftime("%Y%m%d_%H%M%S") + ".txt")
        backup.write_text(target.read_text(encoding="utf-8"), encoding="utf-8")
        print(f"[备份] 旧文案已存到 {backup.name}")
    target.write_text(out, encoding="utf-8")
    print("[OK] 文案已写入 mixcut/script.txt：")
    for i, l in enumerate(result, 1):
        print(f"  {i}. {l}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
