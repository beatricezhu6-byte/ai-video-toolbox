# -*- coding: utf-8 -*-
"""本地视频工作台后端：HTTP 服务 + 任务调度 + 实时日志。
纯本地 127.0.0.1，不联网、不外传。前端 workbench.html。
用法: python workbench.py  然后浏览器打开 http://127.0.0.1:8765
"""
import os
import sys
import json
import threading
import subprocess
import time
from pathlib import Path
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs, unquote

# 启动即把带 ffmpeg 的目录加进 PATH：子进程（auto-editor/Whisper 等）继承后不再报
# "No ffmpeg found"。env_boot 导入时自动执行 ensure_ffmpeg_path()。
import env_boot  # noqa: F401

ROOT = Path(__file__).parent
PY = ROOT / ".venv/Scripts/python.exe"
HOST, PORT = "127.0.0.1", 8765

# 全局任务状态
state = {
    "running": False,
    "task": None,
    "logs": [],
    "start": 0,
    "end": None,
    "returncode": None,
    "result": None,     # ok / fail
    "archive": None,    # 归档文件名
    "current_kind": None,  # 当前任务的英文 kind，前端据此把日志写回正确页面（防切页串页）
    "last": None,       # 上次任务的 {cmd,name,env,error_class,msg}，供重试
}
state_lock = threading.Lock()
_md5_cache = {}   # list_outputs 的 md5 缓存，按 (路径,大小,mtime) 命中，避免每次全库扫
_current_proc = {"p": None, "stop": False}   # 当前子进程 & 用户点停止的标志
# 任务队列：所有任务入队，worker 串行取出来跑——天然不并发，run_task 内部逻辑不动。
task_queue = []          # 待执行 [{id,cmd,name,env,context}]
queue_lock = threading.Lock()
task_history = []        # 最近 30 个已完成任务快照，供「任务列表回看」
_task_seq = [0]          # 自增任务 id
_queue_halt = [False]    # 点「停止」后置 True，worker 跳过队列里所有剩余任务；新任务入队时解除


def log(line):
    with state_lock:
        state["logs"].append(line.rstrip("\r\n"))
        if len(state["logs"]) > 500:
            state["logs"] = state["logs"][-500:]


def run_task(cmd, task_name, extra_env=None, context=None, kind=None):
    """后台跑一个子进程，实时把 stdout/stderr 收到日志。
    context: 归档成功后写进项目记录（folder/topic/params）。"""
    # 注意：不能在持 state_lock 时调用 log()——log() 内部也要拿同一把不可重入锁，
    # 会让第二个点击的线程自锁、整个工作台轮询停摆。先在锁外判重、提示，再进锁改状态。
    with state_lock:
        busy = state["running"]
    if busy:
        log("[X] 有任务正在运行，请等它结束")
        return
    with state_lock:
        # 双重检查：两个线程同时通过上面的判重时，只有一个能进
        if state["running"]:
            return
        state["running"] = True
        state["task"] = task_name
        state["current_kind"] = kind
        state["logs"] = []
        state["start"] = time.time()
        state["end"] = None      # 完成时冻结用时，别让"已归档 用时"一直涨
        state["returncode"] = None
        state["result"] = None
        state["archive"] = None
    log(f"$ {task_name}")
    env = os.environ.copy()
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUNBUFFERED"] = "1"
    if extra_env:
        for k, v in extra_env.items():
            if v is not None:
                env[k] = str(v)
    # 记录成片源文件在任务开始前的修改时间：归档时必须确认本次真的重写了，
    # 否则脚本中途失败(returncode=1)时会把上一次的旧片当成本次成果归档。
    _src_before = {}
    for _n, _rel in (("VLOG 竖屏成片", "vlog/vlog_final.mp4"),
                     ("VLOG 横屏成片", "vlog/vlog_final_horizontal.mp4"),
                     ("新手一键出片", "vlog/vlog_final.mp4"),
                     ("文案成片", "mixcut/script_final.mp4")):
        _p = ROOT / _rel
        _src_before[_n] = _p.stat().st_mtime if _p.exists() else None
    with state_lock:
        _current_proc["p"] = None
        _current_proc["stop"] = False
    try:
        p = subprocess.Popen(
            cmd, cwd=str(ROOT), env=env,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, encoding="utf-8", errors="replace",
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
        with state_lock:
            _current_proc["p"] = p
        # 常见报错 -> 人话提示
        err_hints = [
            ("NoAudioReceived", "配音服务临时不可用，已自动切换本地语音"),
            ("TTS失败", "配音失败，已尝试自动重试"),
            ("找不到素材", "素材文件夹里没有视频，请检查 vlog\\clips 或 mixcut\\clips"),
            ("没有可拼接", "没有成功处理的片段，请检查素材和文案"),
            ("[拦截]", "文案定位体检没过——疑似写成招商稿了，请看日志改文案"),
            ("文案定位体检没过", "文案定位体检没过——疑似写成招商稿了，请改文案再出片"),
            ("画面读取失败", "有个素材视频打不开，已跳过该段"),
        ]
        # "ffmpeg" 单独判断：只在真正报错行（含 Error/failed/Invalid 等）才提示。
        # 以前 err_hints 里放 ("ffmpeg",...) 子串，连 "ffmpeg_libass.exe ..." 命令行、
        # MoviePy 正常写出的日志都被贴"视频处理出错"——成功片也报错误提示。
        _ERR_WORDS = ("error", "failed", "invalid", "cannot", "no such file", "unsupported")
        hinted = set()
        made = {"path": None}   # 本次任务实际产物路径（从 [OK] 行抓），验收用它而非"最新文件"
        for line in p.stdout:
            # 过滤 moviepy 进度条的回车刷新，只留有意义的行
            chunks = line.split("\r") if "\r" in line else [line]
            for s in chunks:
                s = s.strip()
                if not s or ("%" in s and "it/s" in s):
                    continue
                # auto-editor 进度条（⏳Creating new video |██| 94% ETA ...）和它的英文
                # warning 别刷进工作台日志——用户看不懂，还以为是出错（审查三.3）。
                if ("ETA" in s and "%" in s) or s.startswith("⏳") or "█" in s:
                    continue
                if s.startswith("Warning!") or "Could not find application" in s:
                    continue
                log(s)
                if s.startswith("[OK]") and ".mp4" in s:
                    tok = next((x for x in s.split() if x.lower().endswith(".mp4")), None)
                    if tok:
                        made["path"] = tok
                for key, hint in err_hints:
                    if key in s and key not in hinted:
                        log("  → " + hint)
                        hinted.add(key)
                # 环境类报错（缺 ffmpeg/ffmpeg 不在 PATH）不是素材问题，别贴"检查素材格式"误导。
                _is_env_err = any(k in s.lower() for k in ("no ffmpeg found", "ffmpeg must be", "on path", "ffmpeg-location"))
                if ("ffmpeg" in s.lower() and any(w in s.lower() for w in _ERR_WORDS)
                        and "ffmpeg" not in hinted and not _is_env_err):
                    log("  → 视频处理出错，请检查素材格式")
                    hinted.add("ffmpeg")
        p.wait()
        with state_lock:
            state["returncode"] = p.returncode
        # 成片归档：复制到 projects/，带时间戳不覆盖，保留历史
        import shutil
        archive_map = {
            "VLOG 竖屏成片": "vlog/vlog_final.mp4",
            "VLOG 横屏成片": "vlog/vlog_final_horizontal.mp4",
            "新手一键出片": "vlog/vlog_final.mp4",
            "文案成片": "mixcut/script_final.mp4",
        }
        src = archive_map.get(task_name)
        # 退出码1常是 moviepy 收尾删临时文件被拦，成片已写完——按文件有效判断
        ok = p.returncode == 0 or (src and (ROOT / src).exists() and (ROOT / src).stat().st_size > 100000)
        # 用户主动停止：即便留下了旧片/半成品也绝不归档
        # 注意：log() 内部要拿 state_lock，绝不能在 with state_lock 内调用（不可重入锁会自锁）。
        with state_lock:
            stopped = _current_proc["stop"]
        if stopped:
            ok = False
            log("[停止] 不归档")
        # 关键：即使文件有效，也必须是本次任务重写过的（mtime 晚于任务开始），
        # 否则脚本中途失败时会把旧片当新成果归档（曾导致改了文案却出片不变）。
        if ok and src:
            _f = ROOT / src
            _before = _src_before.get(task_name)
            _now = _f.stat().st_mtime if _f.exists() else None
            _rewritten = _now is not None and (_before is None or _now > _before + 0.5)
            if not _rewritten:
                log("[归档跳过] 本次未产出新成片（源文件未在本次任务中更新），拒绝归档旧片")
                ok = False
        # 成片验收（帖子做法：能播放不等于切对，验时长+音视频流）
        if ok and src:
            good, msg = verify_video(ROOT / src)
            log(f"[验收] {msg}" if good else f"[验收失败] {msg}，不归档")
            ok = ok and good
        if src and ok:
            f = ROOT / src
            proj = ROOT / "projects"
            proj.mkdir(exist_ok=True)
            ts = time.strftime("%Y%m%d_%H%M%S")
            prefix = "新手成片" if "新手" in task_name else ("VLOG竖" if "竖屏" in task_name else ("VLOG横" if "横屏" in task_name else "文案"))
            dst = proj / f"{ts}_{prefix}.mp4"
            # 同秒重跑不覆盖：存在则追加 _2/_3（帖子：文件名带时间戳+序号，重跑不覆盖正常输出）
            seq = 2
            while dst.exists():
                dst = proj / f"{ts}_{prefix}_{seq}.mp4"
                seq += 1
            try:
                shutil.copy2(str(f), str(dst))
                with state_lock:
                    state["archive"] = dst.name
                log(f"[归档] {dst.name}")
                # 项目沉淀：记下这条片当初的输入，方便回溯复用
                try:
                    import project_log
                    ctx = context or {}
                    project_log.append(dst.name, task_name,
                                       folder=ctx.get("folder"), topic=ctx.get("topic"),
                                       params=ctx.get("params"))
                except Exception:
                    pass
                # 无字幕版一起归档（同切点）——必须本次生成，不能拿上一次的固定名旧片。
                # 以前只判断存在，脚本中途失败时旧的 _无字幕.mp4 会被当本次产物归档。
                nosub = f.with_name(f.stem + "_无字幕.mp4")
                t_start = state["start"]
                if (nosub.is_file() and nosub.stat().st_size > 100000
                        and nosub.stat().st_mtime > t_start + 0.5):
                    ndst = dst.with_name(dst.stem + "_无字幕.mp4")
                    shutil.copy2(str(nosub), str(ndst))
                    log(f"[归档] 无字幕版 {ndst.name}")
                elif nosub.is_file():
                    log("[归档跳过] 无字幕版不是本次生成，不归档旧文件")
                # 全片字幕表一起归档：QC 字幕门禁（单行/重叠）要按成片名找到同名 .ass
                assf = f.with_suffix(".ass")
                if assf.is_file():
                    adst = dst.with_suffix(".ass")
                    shutil.copy2(str(assf), str(adst))
                    log(f"[归档] 字幕表 {adst.name}")
                # 镜头决策表一起归档：画面对配自检要按成片名找到它
                plan = f.with_name(f.stem + "_镜头表.json")
                if plan.is_file():
                    pdst = dst.with_name(dst.stem + "_镜头表.json")
                    shutil.copy2(str(plan), str(pdst))
                    log(f"[归档] 镜头表 {pdst.name}")
            except Exception as e:
                log(f"[归档失败] {e}")
        # 一条龙：脚本自己写进 projects/，这里补验收（不重复归档）
        if task_name.startswith("一条龙"):
            # 只验收本次 [OK] 记录的产物。以前抓不到就回退"projects 最新 AI解说_*.mp4"，
            # 会把上次成功的旧片当本次成果验收通过（和文案/VLOG 的 mtime 守卫同类问题）。
            target = Path(made["path"]) if made["path"] else None
            if not target or not target.exists():
                log("[验收失败] 本次没有产出成片，不拿旧片充数")
                ok = False
            else:
                good, msg = verify_video(target)
                log(f"[验收] {target.name} {msg}" if good else f"[验收失败] {target.name} {msg}")
                ok = ok and good
        # 失败分类：可重试(临时故障) vs 不可重试(内容/参数问题)
        err_cls, err_msg = None, ""
        if not ok:
            try:
                import batch
                with state_lock:
                    recent = list(state["logs"][-60:])   # 锁内读，别在锁外读共享列表
                err_cls, err_msg = batch.classify("\n".join(recent))
                log(f"[错误分类] {err_cls}：{err_msg}")
            except Exception:
                pass
        with state_lock:
            state["result"] = "ok" if ok else "fail"
            state["end"] = time.time()   # 冻结用时
            state["last"] = {"cmd": cmd, "name": task_name, "env": extra_env,
                             "context": context, "kind": kind,
                             "error_class": err_cls, "error_msg": err_msg, "ok": ok}
        log(f"[完成] {'成功' if ok else '失败'}")
    except Exception as e:
        # traceback 里全是路径栈，用户看不懂。提取最后一行有意义的话 + 下一步提示。
        import traceback
        tb = traceback.format_exc()
        last = next((ln.strip() for ln in reversed(tb.splitlines())
                     if ln.strip() and not ln.strip().startswith("File ")), str(e))
        log(f"[X] 启动失败：{last[:150]}")
        log("  → 可到「工具」页看详细日志；若是路径问题，检查填的路径是否正确")
    finally:
        with state_lock:
            state["running"] = False


# ============ 任务队列 ============
# 保留 run_task 原样（死锁/停止/归档修复都在里面），只在它外面包一层串行 worker。
def enqueue(cmd, task_name, extra_env=None, context=None, kind=None):
    """把任务放进队列，返回任务 id。worker 会按顺序一个一个跑。"""
    with queue_lock:
        _task_seq[0] += 1
        tid = _task_seq[0]
        task_queue.append({"id": tid, "cmd": cmd, "name": task_name,
                           "env": extra_env, "context": context, "kind": kind})
        _queue_halt[0] = False   # 有新任务进来，解除之前「停止」的拦截
    return tid


def queue_snapshot():
    """给前端看：当前任务 + 排队中的任务 + 历史。全在锁内拷快照，锁外不用。"""
    with queue_lock:
        queued = [{"id": t["id"], "name": t["name"]} for t in list(task_queue)]
    with state_lock:
        cur = {"id": state.get("cur_id"), "name": state["task"],
               "running": state["running"], "result": state["result"]} if state["running"] else None
        hist = list(task_history[-30:])
    return {"current": cur, "queued": queued, "history": hist}


def queue_worker():
    """后台守护线程：从队列取任务，串行跑。一次只跑一个，绝不并发。"""
    while True:
        with queue_lock:
            if _queue_halt[0]:
                # 用户点了停止：队列里的剩余任务全部作废，不跑
                task_queue.clear()
                task = None
            elif not task_queue:
                task = None
            else:
                task = task_queue.pop(0)
        if task is None:
            time.sleep(0.3)
            continue
        # 双重检查：pop 之后到真正开跑之间，用户可能刚好点了停止。
        # 只在上层检查不够——那个窗口里 task 已经被取出，队列里看不到它了。
        with queue_lock:
            if _queue_halt[0]:
                continue
        with state_lock:
            state["cur_id"] = task["id"]
        run_task(task["cmd"], task["name"], task["env"], task["context"], task.get("kind"))
        # 一个任务跑完，记一条历史快照（供列表回看）
        with state_lock:
            snap = {
                "id": task["id"], "name": task["name"],
                "result": state["result"], "archive": state["archive"],
                "error_class": (state["last"] or {}).get("error_class"),
                "error_msg": (state["last"] or {}).get("error_msg"),
                "time": time.strftime("%H:%M:%S"),
            }
        with queue_lock:
            task_history.append(snap)
            if len(task_history) > 30:
                task_history.pop(0)


def start_queue_worker():
    threading.Thread(target=queue_worker, name="queue-worker", daemon=True).start()


def golden_path():
    return ROOT / "golden" / "standard.mp4"


def golden_status():
    p = golden_path()
    if not p.is_file():
        return {"exists": False}
    s = p.stat()
    return {"exists": True, "name": p.name, "size": round(s.st_size / 1048576, 1),
            "time": time.strftime("%m-%d %H:%M", time.localtime(s.st_mtime))}


def set_golden(name):
    """把成片库里的一条设为黄金样本（复制，不移动原片）。"""
    src = ROOT / "projects" / name
    if not src.is_file() or ROOT not in src.resolve().parents:
        return False, "成片不存在"
    good, msg = verify_video(src)
    if not good:
        return False, f"这条成片不合格，不能当样本：{msg}"
    dst = golden_path()
    dst.parent.mkdir(parents=True, exist_ok=True)
    import shutil
    shutil.copy2(str(src), str(dst))
    return True, f"已设为黄金样本：{name}"


def golden_check(name=None):
    """拿当前标准片对比指定成片（默认最新）。返回报告文本。"""
    std = golden_path()
    if not std.is_file():
        return "还没设黄金样本。去成片库点「设为样本」先设一条。"
    if name:
        test = ROOT / "projects" / name
    else:
        proj = ROOT / "projects"
        test = max(proj.glob("*.mp4"), key=lambda x: x.stat().st_mtime, default=None) if proj.is_dir() else None
    if not test or not Path(test).is_file():
        return "成片库里没有可对比的视频。"
    try:
        r = subprocess.run([str(PY), str(ROOT / "golden_check.py"), str(std), str(test), "10"],
                           cwd=str(ROOT), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                           text=True, encoding="utf-8", errors="replace", timeout=180,
                           creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
        return r.stdout.strip() or f"(无输出, 退出码 {r.returncode})"
    except Exception as e:
        return f"对比失败：{e}"


def verify_video(path):
    """用 ffmpeg 探测成片：时长>1秒、视频流+音频流齐全。返回 (是否合格, 说明)。"""
    import re
    ff = ROOT / "ffmpeg_libass.exe"
    # 分开判断：缺 ffmpeg 是环境问题（要先装/下载 ffmpeg_libass.exe），
    # 不是成片坏了。以前两者都报"文件不存在"，把环境问题误判成成片问题。
    if not ff.exists():
        return False, "缺 ffmpeg_libass.exe（环境问题，请先下载完整版 ffmpeg）"
    if not Path(path).exists():
        return False, "成片文件不存在"
    try:
        r = subprocess.run([str(ff), "-i", str(path)], stdout=subprocess.PIPE,
                           stderr=subprocess.STDOUT, text=True, encoding="utf-8",
                           errors="replace", timeout=20,
                           creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
        info = r.stdout
        dur = re.search(r"Duration:\s*(\d+):(\d+):([\d.]+)", info)
        if not dur:
            return False, "读不到时长"
        secs = int(dur.group(1)) * 3600 + int(dur.group(2)) * 60 + float(dur.group(3))
        if secs < 1:
            return False, f"时长过短 {secs:.1f}s"
        vm = re.search(r"Stream #.*Video:\s*(\w+)", info)
        has_v = vm is not None
        has_a = re.search(r"Stream #.*Audio:", info) is not None
        if not has_v:
            return False, "无视频流"
        if not has_a:
            return False, "无音频流"
        # 编码/分辨率/帧率一并核对（CSDN：烧录后校验不能只看能播放）
        codec = vm.group(1).lower()
        rm = re.search(r"Stream #.*Video:.*?(\d{2,5})x(\d{2,5})", info)
        fm = re.search(r"(\d+(?:\.\d+)?)\s*fps", info)
        res = f"{rm.group(1)}x{rm.group(2)}" if rm else "?"
        fps = f"{fm.group(1)}fps" if fm else "?fps"
        if codec not in ("h264", "hevc", "av1"):
            return False, f"编码异常 {codec} / {res} / {fps}"
        return True, f"{secs:.1f}s 音视频正常 / {codec} {res} {fps}"
    except Exception as e:
        return False, f"探测失败 {str(e)[:40]}"


def list_videos(folder):
    d = ROOT / folder
    if not d.is_dir():
        return []
    ext = {".mp4", ".mov", ".mkv", ".avi", ".webm", ".flv"}
    out = []
    for p in sorted(d.iterdir()):
        if p.suffix.lower() in ext:
            out.append({"name": p.name, "size": round(p.stat().st_size / 1048576, 1)})
    return out


def list_outputs():
    """成片库：优先列 projects/ 里的历史归档，再补当前 vlog/mixcut 的最新成片。

    去重复：同一条片在 projects 归档和 mixcut 当前各存一份（内容完全一样），
    之前按大小(MB)判断太粗糙、且"最新"段根本没去重，导致同一条片列两次。
    改成按 md5 精确比对，一条片只显示一次。
    """
    import hashlib
    # 缓存：成片不动就不重复算 md5（每次任务完成/打开成片库都会调这里，全库流式哈希很慢）
    global _md5_cache
    def _md5(p):
        st = p.stat()
        key = (str(p), st.st_size, st.st_mtime)
        if key in _md5_cache:
            return _md5_cache[key]
        h = hashlib.md5()
        with p.open("rb") as fh:
            for chunk in iter(lambda: fh.read(1 << 20), b""):
                h.update(chunk)
        val = h.hexdigest()
        _md5_cache[key] = val
        return val

    out = []
    seen = set()
    # 历史归档
    proj = ROOT / "projects"
    if proj.is_dir():
        for p in sorted(proj.glob("*.mp4")):
            # 无字幕版是主片的附属文件（都有对应主片），不单独占一个成片卡片。
            if "_无字幕" in p.name:
                continue
            stat = p.stat()
            ns = p.with_name(p.stem + "_无字幕.mp4")
            out.append({
                "name": p.name, "folder": "projects", "path": str(p),
                "size": round(stat.st_size / 1048576, 1),
                "time": time.strftime("%m-%d %H:%M", time.localtime(stat.st_mtime)),
                "ts": stat.st_mtime,   # 排序用真实时间戳（字符串跨年会错乱）
                "url": f"/video/projects/{p.name}",
                "nosub": f"/video/projects/{ns.name}" if ns.is_file() else None,
            })
            seen.add(_md5(p))
    # 当前最新：内容和归档重复的不再单列（同一条片只显示一次）
    for folder in ("vlog", "mixcut"):
        d = ROOT / folder
        if not d.is_dir():
            continue
        for name in ("vlog_final.mp4", "vlog_final_horizontal.mp4", "script_final.mp4"):
            f = d / name
            if not f.is_file():
                continue
            h = _md5(f)
            if h in seen:
                continue
            seen.add(h)
            stat = f.stat()
            ns = f.with_name(f.stem + "_无字幕.mp4")
            out.append({
                "name": name + " (最新)", "folder": folder, "path": str(f),
                "size": round(stat.st_size / 1048576, 1),
                "time": time.strftime("%m-%d %H:%M", time.localtime(stat.st_mtime)),
                "ts": stat.st_mtime,
                "url": f"/video/{folder}/{name}",
                "nosub": f"/video/{folder}/{ns.name}" if ns.is_file() else None,
            })
    # 按真实 mtime 排序，不用格式化字符串（跨年时 "12-31" > "01-01" 会把旧片排前面）
    return sorted(out, key=lambda x: x.get("ts", 0), reverse=True)


def thumb_for(name):
    """给成片抽一张首帧缩略图，缓存到 vlog/_tmp/thumbs/。
    缓存名带 mtime，片换了自动重抽；只抽一次，之后直接发缓存图。
    返回 (路径, 错误)；缺 ffmpeg 或抽帧失败返回错误让前端优雅降级。"""
    # name 形如 "20261126_xxx.mp4" 或 "script_final.mp4 (最新)"
    base = name.replace(" (最新)", "")
    # 在 projects/ 和两个当前目录里找这个文件（白名单式，拒绝 .. 和分隔符）
    if "/" in base or "\\" in base or ".." in base:
        return None, "文件名不合法"
    src = None
    for d in (ROOT / "projects", ROOT / "vlog", ROOT / "mixcut"):
        p = d / base
        if p.is_file():
            src = p
            break
    if src is None:
        return None, "找不到成片"
    cache_dir = ROOT / "vlog" / "_tmp" / "thumbs"
    cache_dir.mkdir(parents=True, exist_ok=True)
    st = src.stat()
    import hashlib
    key = hashlib.md5((base + "|" + str(int(st.st_mtime)) + "|" + str(st.st_size)).encode()).hexdigest()[:16]
    out = cache_dir / (key + ".jpg")
    if out.is_file() and out.stat().st_size > 1000:
        return out, None
    ff = ROOT / "ffmpeg_libass.exe"
    if not ff.exists():
        return None, "缺 ffmpeg"
    try:
        r = subprocess.run(
            [str(ff), "-y", "-ss", "1", "-i", str(src), "-frames:v", "1",
             "-vf", "scale=320:-2", "-q:v", "5", str(out)],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=30)
        if r.returncode != 0 or not out.exists() or out.stat().st_size < 1000:
            return None, "抽帧失败"
        return out, None
    except Exception as e:
        return None, str(e)[:40]


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _json(self, data, code=200):
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _file(self, path, content_type):
        """流式发文件（64KB 分块，不整段读进内存）+ 完整 Range 支持。
        Range 三种形式都解析：bytes=start-end / start- / -N(后缀)。
        成片可能几百 MB，read_bytes 一次吞进内存 + 每张卡 preload 会 OOM；
        拖动进度条发 Range 时以前还会把整段发完（Content-Range 说 0-99 却给全片）。"""
        if not path.exists():
            self.send_error(404)
            return
        size = path.stat().st_size
        start, end = 0, size - 1
        range_hdr = self.headers.get("Range", "")
        is_range = False
        if range_hdr.startswith("bytes="):
            spec = range_hdr[6:].strip()
            try:
                if "," in spec:      # 多段不支持，按单段第一区间处理
                    spec = spec.split(",")[0].strip()
                if "-" in spec:
                    a, b = spec.split("-", 1)
                    if a.strip() == "":            # bytes=-N 后缀
                        n = int(b)
                        if n > 0:
                            start = max(0, size - n)
                            end = size - 1
                            is_range = True
                    else:
                        start = int(a)
                        end = int(b) if b.strip() else size - 1
                        start = max(0, min(start, size - 1))
                        end = min(end, size - 1)
                        if end >= start:
                            is_range = True
            except Exception:
                is_range = False
        length = end - start + 1
        self.send_response(206 if is_range else 200)
        self.send_header("Content-Type", content_type)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(length))
        if is_range:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.end_headers()
        try:
            with path.open("rb") as fh:
                fh.seek(start)
                left = length
                while left > 0:
                    chunk = fh.read(min(65536, left))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    left -= len(chunk)
        except (BrokenPipeError, ConnectionResetError):
            pass   # 客户端关掉预览/拖动进度条，属正常，不算错误

    def do_GET(self):
        u = urlparse(self.path)
        path = u.path
        if path in ("/", "/index.html"):
            self._file(ROOT / "workbench.html", "text/html; charset=utf-8")
        elif path == "/help":
            h = ROOT / "help.html"
            if h.is_file():
                self._file(h, "text/html; charset=utf-8")
            else:
                self.send_error(404)
        elif path == "/api/health":
            # 轻量环境自检：只查关键文件/依赖是否就绪，首页指示灯用。
            # 不跑 check_env 全量（那是安装时用的，慢）。
            miss = []
            if not (ROOT / "ffmpeg_libass.exe").exists():
                miss.append("ffmpeg")
            if not (ROOT / ".venv/Scripts/python.exe").exists():
                miss.append("Python环境")
            for mod in ("moviepy", "numpy", "cv2", "PIL"):
                try:
                    __import__(mod)
                except Exception:
                    miss.append(mod)
            self._json({"ok": not miss, "missing": miss})
        elif path == "/api/status":
            # 锁内只拷快照，锁外再写 socket——慢客户端/网络阻塞不能拖住其它请求和任务线程。
            with state_lock:
                snap = {
                    "running": state["running"], "task": state["task"],
                    "logs": list(state["logs"][-80:]), "returncode": state["returncode"],
                    "result": state["result"], "archive": state["archive"],
                    "kind": state.get("current_kind"),
                    "error_class": (state["last"] or {}).get("error_class"),
                    "error_msg": (state["last"] or {}).get("error_msg"),
                    "elapsed": round((state["end"] or time.time()) - state["start"], 1) if state["start"] else 0,
                    "stamp": state["start"],
                }
            self._json(snap)
        elif path == "/api/queue":
            self._json(queue_snapshot())
        elif path == "/api/thumb":
            name = parse_qs(u.query).get("name", [""])[0]
            img, err = thumb_for(name)
            if img is None:
                self.send_error(404)
                return
            self._file(img, "image/jpeg")
        elif path == "/api/clips":
            q = parse_qs(u.query)
            folder = q.get("folder", ["vlog/clips"])[0]
            self._json(list_videos(folder))
        elif path == "/api/inbox":
            # 新手模式：列投料口素材 + 数量
            import one_click
            items = one_click.list_inbox(ROOT / "投料口")
            self._json({"folder": str(ROOT / "投料口"),
                        "count": len(items),
                        "files": [{"name": p.name, "mb": round(p.stat().st_size / 1024 / 1024, 1)}
                                  for p in items]})
        elif path == "/api/outputs":
            self._json(list_outputs())
        elif path == "/api/history":
            import project_log
            q = parse_qs(u.query)
            name = q.get("name", [None])[0]
            self._json(project_log.for_archive(name) if name else project_log.read_all())
        elif path == "/api/assetlib":
            import assetlib
            self._json(assetlib.summary())
        elif path == "/api/golden":
            self._json(golden_status())
        elif path == "/api/edl":
            import edl
            self._json(edl.list_all())
        elif path.startswith("/static/"):
            name = unquote(path[len("/static/"):])
            f = ROOT / "static" / name
            if f.is_file() and ROOT in f.resolve().parents:
                self._file(f, "image/png")
            else:
                self.send_error(404)
        elif path == "/api/tmpimg":
            # 体检报告/图：只读 vlog/_tmp 下的 png 和 json，防目录穿越
            q = parse_qs(u.query)
            name = q.get("name", [""])[0]
            base = (ROOT / "vlog/_tmp").resolve()
            f = (base / name).resolve()
            if f.is_file() and f.parent == base and name.endswith((".png", ".json")):
                self._file(f, "image/png" if name.endswith(".png") else "application/json; charset=utf-8")
            else:
                self.send_error(404)
        elif path == "/api/readscript":
            f = ROOT / "mixcut/script.txt"
            self._json({"ok": True, "content": f.read_text(encoding="utf-8") if f.exists() else ""})
        elif path == "/api/settings":
            import config_store
            self._json(config_store.load())
        elif path.startswith("/video/"):
            # /video/{folder}/{name}
            parts = path[len("/video/"):].split("/", 1)
            if len(parts) == 2:
                folder, name = parts
                f = ROOT / folder / unquote(name)
                if f.is_file() and ROOT in f.resolve().parents:
                    self._file(f, "video/mp4")   # 流式 + Range 统一在 _file 处理
                else:
                    self.send_error(404)
            else:
                self.send_error(404)
        else:
            self.send_error(404)

    def do_POST(self):
        u = urlparse(self.path)
        path = u.path
        # 本地安全：只接受同源的 application/json 请求。
        # 任意网页可用 no-cors 向 127.0.0.1:8765 提交 text/plain 触发改名/删除/跑任务（CSRF），
        # 这里校验 Content-Type 和 Host，把跨站表单/无类型请求挡在门外。
        ctype = (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()
        if ctype != "application/json":
            self._json({"ok": False, "msg": "仅接受 application/json"}, 415); return
        host = (self.headers.get("Host") or "").split(":")[0]
        if host not in ("127.0.0.1", "localhost"):
            self._json({"ok": False, "msg": "非法来源"}, 403); return
        length = int(self.headers.get("Content-Length", 0))
        raw = self.rfile.read(length).decode("utf-8") if length else "{}"
        try:
            data = json.loads(raw)
        except Exception:
            data = {}
        if path == "/api/run":
            kind = data.get("kind", "")
            _p = data.get("params", {}) or {}
            # edl / folder 允许放顶层或 params 里（前端两种传法都兼容）
            for _k in ("edl", "folder"):
                if _k not in data and _k in _p:
                    data[_k] = _p[_k]
            vfolder = _p.get("folder") or data.get("folder") or "vlog/clips"
            cmds = {
                "vlog_v": [str(PY), "vlog_make.py", vfolder, "vlog_final.mp4", "vertical"],
                "vlog_h": [str(PY), "vlog_make.py", vfolder, "vlog_final.mp4", "horizontal"],
                "mix": [str(PY), "mix_with_index.py", str(ROOT / "mixcut/script.txt"),
                        str(ROOT / (_p.get("folder") or data.get("folder") or "mixcut/clips")),
                        data.get("mode", "shunxu")],
                # auto_editor 默认从 PATH 找 ffmpeg，本机只有工具箱的 ffmpeg_libass.exe，
                # 不加 --ffmpeg-location 会报 "No ffmpeg found"（视频本身没问题）。
                "silence": [str(PY), "-m", "auto_editor", data.get("video", ""), "--margin", "0.2s",
                            "--ffmpeg-location", str(ROOT / "ffmpeg_libass.exe"),
                            # 别让 auto-editor 跑完尝试打开播放器（沙箱里必失败，刷一行英文 warning）
                            "--no-open"],
                "autocut": [str(PY), "simple_cut.py", data.get("video", "")],
                "writer": [str(PY), "local_writer.py",
                           data.get("folder", "vlog/clips"), data.get("topic", "一段日常vlog"), "4"],
                "auto_vlog": [str(PY), "auto_vlog.py",
                              data.get("folder", "vlog/clips"), data.get("topic", "一段日常vlog")]
                             + (["--resume"] if data.get("resume") else []),
                # 生成决策表走 vlog_make 的 --make-edl：它有 is_dir 保护，传错文件夹只给中文提示、
                # 不再抛 traceback；且复用统一素材扫描逻辑。别直接调 edl.py make（无校验）。
                "edl_make": [str(PY), "vlog_make.py", data.get("folder", "vlog/clips"),
                             "vlog_final.mp4", "--make-edl"],
                "edl_render_v": [str(PY), "vlog_make.py", data.get("folder", "vlog/clips"),
                                 "vlog_final.mp4", "vertical", "--from-edl", data.get("edl", "")],
                "edl_render_h": [str(PY), "vlog_make.py", data.get("folder", "vlog/clips"),
                                 "vlog_final.mp4", "horizontal", "--from-edl", data.get("edl", "")],
                "filler": [str(PY), "filler_words.py", data.get("srt", ""), data.get("md", "")],
                "qc": [str(PY), "qc_check.py", data.get("video", ""),
                       "--sheet", str(ROOT / "vlog/_tmp/接触表.png")],
                "qc_look": [str(PY), "qc_look.py", data.get("video", ""),
                            "--json", str(ROOT / "vlog/_tmp/观感报告.json")],
                "qc_pair": [str(PY), "qc_pairing.py", data.get("video", ""),
                            "--json", str(ROOT / "vlog/_tmp/画面对配报告.json")],
                "qc_script": [str(PY), "qc_script.py", str(ROOT / "mixcut/script.txt"),
                              "--json", str(ROOT / "vlog/_tmp/文案体检报告.json")],
                "shots": [str(PY), "video_shots.py", data.get("video", ""),
                          "--block", str((_p.get("block") or 20)), "--topk", str(_p.get("k") or 3)],
                "publish": [str(PY), "publish_pack.py", data.get("video", "")],
                "vlog_sub": [str(PY), "vlog_segment_sub.py", data.get("video", ""),
                             data.get("txt", str(ROOT / "mixcut/vlog_sub.txt"))],
                "placard": [str(PY), "overlay_placard.py", data.get("video", ""),
                            "--x=" + str(data.get("x", 0.58)),
                            "--y=" + str(data.get("y", 0.24)),
                            "--h=" + str(data.get("h", 0.62))],
                "vision": [str(PY), "vision_index.py",
                           data.get("folder", "vlog/clips"), "--rebuild"],
                "oneclick": [str(PY), "one_click.py", str(ROOT / "投料口")],
                "batch": [str(PY), "batch_variants.py",
                          str(ROOT / (data.get("folder") or _p.get("folder") or "vlog/clips"))],
            }
            if kind not in cmds:
                self._json({"ok": False, "msg": "未知任务"}, 400)
                return
            if kind in ("silence", "autocut", "qc", "qc_look", "qc_pair", "shots", "publish", "vlog_sub", "placard") and not data.get("video"):
                self._json({"ok": False, "msg": "请先填视频路径"}, 400)
                return
            if kind == "filler" and (not data.get("srt") or not data.get("md")):
                self._json({"ok": False, "msg": "请填字幕.srt 和勾选.md 路径"}, 400)
                return
            if kind in ("edl_render_v", "edl_render_h") and not data.get("edl"):
                self._json({"ok": False, "msg": "请先选一张决策表"}, 400)
                return
            names = {
                "vlog_v": "VLOG 竖屏成片", "vlog_h": "VLOG 横屏成片",
                "mix": "文案成片", "silence": "去静音", "autocut": "字幕剪辑",
                "writer": "本地AI写文案", "auto_vlog": "一条龙·AI文案竖屏成片",
                "edl_make": "生成决策表", "edl_render_v": "VLOG 竖屏成片", "edl_render_h": "VLOG 横屏成片",
                "filler": "去填充词/重复镜头", "qc": "技术体检QC", "qc_look": "观感体检QC", "qc_pair": "画面对配自检", "qc_script": "文案定位体检", "shots": "镜头摘要集锦",
                "publish": "发布素材包", "vlog_sub": "VLOG分段字幕", "batch": "批量出多版",
                "placard": "聚合码牌叠加", "vision": "画面识别建索引",
                "oneclick": "新手一键出片",
            }
            # UI 传来的参数 -> 环境变量（vlog）
            params = data.get("params", {}) or {}
            extra_env = {}
            for key, envname in (("bgm_vol", "WB_BGM_VOL"), ("transition", "WB_TRANSITION"),
                                 ("max_clip", "WB_MAX_CLIP"), ("smart_crop", "WB_SMART_CROP"),
                                 ("auto_trim", "WB_AUTO_TRIM"), ("loud_norm", "WB_LOUD_NORM"),
                                 ("duck_bgm", "WB_DUCK_BGM")):
                if key in params:
                    extra_env[envname] = params[key]
            if "sort_by" in params:
                extra_env["WB_SORT_BY"] = params["sort_by"]
            if params.get("orient"):
                extra_env["WB_ORIENT"] = params["orient"]
            # 文案成片：自动带视觉索引，让没写 #画面= 的文案也能按画面内容配镜头
            # 优先用素材文件夹自己的索引（换素材不失效），没有才退回根目录旧索引
            if kind == "mix":
                _clipdir = ROOT / (_p.get("folder") or data.get("folder") or "mixcut/clips")
                _vidx = _clipdir / ".vision_index.json"
                if not _vidx.exists():
                    _vidx = ROOT / "vision_index.json"
                if _vidx.exists():
                    extra_env["WB_VISION_INDEX"] = str(_vidx)
                    log(f"[视觉索引] 用 {_vidx}")   # pythonw 下 print 无控制台，写进前端日志
            # 字幕场景/玩法：下拉值只写 settings.json 作"默认值"，绝不碰 script.txt。
            # mix_cut 里 SUB_STYLE 读 settings.json 当默认，script.txt 首行 #玩法=/#场景=
            # 作为单条 override 传 style_override/scene_override，天然"手写优先"。
            # 以前这里改写 script.txt 会删掉用户手写的 #玩法=、重排头部、统一 LF，
            # 毁掉 README 承诺的"首行单条覆盖"——下拉只能是未写时的默认。
            if kind == "mix" and (params.get("scene") or params.get("style")):
                import config_store
                cfg = config_store.load()
                if params.get("scene"):
                    cfg.setdefault("subtitle", {})["scene"] = str(params["scene"])
                if params.get("style"):
                    cfg.setdefault("subtitle", {})["style"] = str(params["style"])
                config_store.save(cfg)
            context = {"folder": data.get("folder") or _p.get("folder"),
                       "topic": data.get("topic") or _p.get("topic"),
                       "params": _p or None}
            tid = enqueue(cmds[kind], names[kind], extra_env, context, kind=kind)
            with queue_lock:
                ahead = len(task_queue) - 1
            self._json({"ok": True, "id": tid, "queued": ahead})
        elif path == "/api/stop":
            # 用户点"停止"：标记并终止当前子进程。子进程被杀后 run_task 会走失败分支，
            # 因结果不是 ok 且产物未重写，不会归档半成品。
            with state_lock:
                running = state["running"]
                p = _current_proc["p"]
                if running and p is not None:
                    _current_proc["stop"] = True
            if not running or p is None:
                self._json({"ok": False, "msg": "当前没有正在运行的任务"}, 400)
                return
            # 关键顺序：先清队列 + 置 halt，再杀进程。
            # 若先杀进程，run_task 会立刻返回、worker 抢在 halt 前 pop 出下一个任务开跑，
            # 造成"点了停止，队列里的任务却偷偷跑了"。halt 必须在杀进程前就位。
            with queue_lock:
                dropped = len(task_queue)
                task_queue.clear()
                _queue_halt[0] = True
            try:
                # 必须杀整棵进程树：脚本会再起 ffmpeg/python 子进程，它们继承了 stdout 管道。
                # 只 terminate 主进程，管道不关，run_task 会卡在 for line in p.stdout。
                import platform
                if platform.system() == "Windows":
                    subprocess.run(["taskkill", "/PID", str(p.pid), "/T", "/F"],
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10)
                else:
                    p.terminate()
                log("[停止] 用户中止任务，不归档半成品" + (f"，已清空排队的 {dropped} 个任务" if dropped else ""))
                self._json({"ok": True, "dropped": dropped})
            except Exception as e:
                self._json({"ok": False, "msg": str(e)}, 400)
            return
        elif path == "/api/queue/clear":
            # 只清空排队中的任务，不打断正在跑的当前任务
            with queue_lock:
                dropped = len(task_queue)
                task_queue.clear()
            log(f"[队列] 已清空排队的 {dropped} 个任务")
            self._json({"ok": True, "dropped": dropped})
        elif path == "/api/retry":
            last = state["last"]
            if not last or last.get("ok") or last.get("error_class") != "retryable":
                msg = "上次没有可重试的失败（只有临时故障才能重试，内容/参数错先修输入）"
                self._json({"ok": False, "msg": msg}, 400)
                return
            if state["running"]:
                self._json({"ok": False, "msg": "有任务正在运行"}, 400)
                return
            enqueue(last["cmd"], last["name"], last.get("env"), last.get("context"), kind=last.get("kind"))
            self._json({"ok": True})
        elif path == "/api/golden/set":
            ok, msg = set_golden(data.get("name", ""))
            self._json({"ok": ok, "msg": msg})
        elif path == "/api/golden/check":
            self._json({"ok": True, "report": golden_check(data.get("name") or None)})
        elif path == "/api/settings":
            # 保存统一配置（唯一真相源 settings.json）
            import config_store
            cfg = data.get("config", {})
            if isinstance(cfg, dict):
                # 品牌配置保存前先校验，别等出片才发现颜色写错/logo 不存在（审查第20条）
                brand = cfg.get("brand")
                if isinstance(brand, dict):
                    import re as _re
                    for key in ("color", "color2"):
                        v = brand.get(key)
                        if v and not _re.fullmatch(r"#[0-9a-fA-F]{6}", str(v)):
                            self._json({"ok": False, "msg": f"{key} 要写 #RRGGBB 格式，如 #C9A27A"}, 400)
                            return
                    logo = str(brand.get("logo") or "").strip()
                    if logo:
                        # logo 允许 "品牌/logo.png" 或纯文件名（默认在品牌文件夹）
                        lp = (ROOT / logo) if ("/" in logo or "\\" in logo) else (ROOT / "品牌" / logo)
                        if not lp.is_file():
                            self._json({"ok": False, "msg": f"logo 文件不存在：{logo}（放到品牌文件夹）"}, 400)
                            return
                # 合并保存：前端可能只提交一部分（如只改 subtitle.template），
                # 不能因此抹掉 vlog/voice 等其它配置（曾被局部POST覆盖过）
                config_store.save(cfg, merge=True)
                self._json({"ok": True, "config": config_store.load()})
            else:
                self._json({"ok": False, "msg": "配置格式错误"}, 400)
        elif path == "/api/script":
            # 保存文案
            content = data.get("content", "")
            (ROOT / "mixcut/script.txt").write_text(content, encoding="utf-8")
            self._json({"ok": True})
        elif path == "/api/readscript":
            f = ROOT / "mixcut/script.txt"
            self._json({"ok": True, "content": f.read_text(encoding="utf-8") if f.exists() else ""})
        elif path == "/api/rename":
            old, new = data.get("old", ""), data.get("new", "").strip()
            proj = (ROOT / "projects").resolve()
            f = (proj / old).resolve()
            # 路径穿越防护：源必须在 projects 内，新名不能带分隔符/..（否则可把任意文件搬进 projects）
            if (".." in old or "/" in old or "\\" in old or not new
                    or "/" in new or "\\" in new or ".." in new
                    or proj not in f.parents or not f.is_file()):
                self._json({"ok": False, "msg": "参数无效"}, 400); return
            if not new.lower().endswith(".mp4"):
                new += ".mp4"
            try:
                f.rename(proj / new)
                # 伴随文件跟主片一起改名，否则 QC 字幕门禁（同名 .ass）、画面对配（同名
                # _镜头表.json）、无字幕版都找不到——"看记录/画面对配"会断链（审查第6条）。
                old_stem, new_stem = f.stem, Path(new).stem
                for suffix in (".ass", "_无字幕.mp4", "_镜头表.json", "_画面对配报告.json"):
                    s = proj / (old_stem + suffix)
                    if s.is_file():
                        s.rename(proj / (new_stem + suffix))
                # 项目记录里的 archive 名同步改，不然 for_archive(新名) 查不到这条片
                try:
                    import project_log
                    project_log.rename_archive(old, new)
                except Exception:
                    pass
                self._json({"ok": True})
            except Exception as e:
                self._json({"ok": False, "msg": str(e)}, 400)
        elif path == "/api/delete":
            name = data.get("name", "")
            proj = (ROOT / "projects").resolve()
            f = (proj / name).resolve()
            if (".." in name or "/" in name or "\\" in name
                    or not f.is_file() or proj not in f.parents):
                self._json({"ok": False, "msg": "文件无效"}, 400); return
            try:
                import send2trash
                # 伴随文件一起送回收站，别留孤儿（删了主片还剩 .ass/镜头表/无字幕版）
                targets = [f]
                for suffix in (".ass", "_无字幕.mp4", "_镜头表.json", "_画面对配报告.json"):
                    s = proj / (f.stem + suffix)
                    if s.is_file():
                        targets.append(s)
                for t in targets:
                    send2trash.send2trash(str(t))
                # 项目记录里对应条目一起删，避免"看记录"指向已不存在的片
                try:
                    import project_log
                    project_log.remove_archive(name)
                except Exception:
                    pass
                self._json({"ok": True})
            except Exception as e:
                self._json({"ok": False, "msg": str(e)}, 400)
        elif path == "/api/openfolder":
            folder = data.get("folder", "projects")
            # 白名单：只允许打开工具内已知的目录，不接受任意路径
            ALLOW_FOLDERS = {"projects", "投料口", "mixcut/clips", "vlog/clips",
                             "品牌", "vlog", "mixcut", "edl", "vlog/_tmp"}
            if folder not in ALLOW_FOLDERS:
                self._json({"ok": False, "msg": "目录不在允许范围"}, 400); return
            d = ROOT / folder
            d.mkdir(exist_ok=True)
            try:
                if os.name == "nt":
                    os.startfile(str(d))
                self._json({"ok": True})
            except Exception as e:
                self._json({"ok": False, "msg": str(e)}, 400)
        else:
            self.send_error(404)


if __name__ == "__main__":
    print(f"工作台已启动: http://{HOST}:{PORT}")
    print("按 Ctrl+C 停止")
    start_queue_worker()
    try:
        ThreadingHTTPServer((HOST, PORT), Handler).serve_forever()
    except KeyboardInterrupt:
        print("\n已停止")
