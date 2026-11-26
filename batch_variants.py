# -*- coding: utf-8 -*-
"""批量出多版：同一份文案，一次出 3 个成套风格的版本供客户挑。

三版在三个维度都不同（不是只换字幕颜色）：
  配音韵律（平稳/起伏/激情）+ 字幕风格 + 画面搭配（同意图换不同素材）。
文案里的 #画面= 按每版换成语义相近的另一段素材，不动正式 script.txt。
跑完恢复原来的配置和文案。零额外下载、不改素材文件。

用法: python batch_variants.py <clips_dir> [n]
"""
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).parent
PY = ROOT / ".venv/Scripts/python.exe"
SCRIPT = ROOT / "mixcut/script.txt"
PROJ = ROOT / "projects"
SETTINGS = ROOT / "settings.json"
TMP = ROOT / "_tmp"

# 三套成套风格：字幕 / 配音韵律(sdp,noise,noise_w,speed) / 画面意图替换表
# 画面替换：把原 #画面= 的关键词换成语义相近、但指向不同素材的词。
# 素材只有 9 段，替换表只在这 9 段里选，绝不配错类别（支付场景内轮换）。
STYLES = [
    {
        "name": "稳重专业",
        "template": "经典大字",
        "voice": dict(speed=1.06, sdp=0.3, noise=0.6, noise_w=0.8),
        # 稳重：主线素材原样（进店→收银→码牌老板→收款）
        "lines": [None, None, None, None, None, None, None],
    },
    {
        "name": "轻快亲切",
        "template": "探店促销",
        "voice": dict(speed=1.12, sdp=0.5, noise=0.7, noise_w=0.9),
        # 轻快：生活感——进店换人群、收款省心换吃拉面、顾客扫码换人群；码牌/老板扫码是专属画面不动
        "lines": ["第一视角商场人群", "第一视角柜台扫码付款", None, None,
                  "第一视角柜台扫码付款", "第一视角吃拉面", "第一视角商场人群"],
    },
    {
        "name": "激情促销",
        "template": "知识干货",
        "voice": dict(speed=1.16, sdp=0.9, noise=0.9, noise_w=1.1),
        # 激情：成交感——付款快换支付成功界面、收款省心换货架；码牌/老板扫码专属不动
        "lines": [None, "第一视角柜台扫码付款", None, None,
                  "支付成功界面", "第一视角超市货架购物车", "第一视角柜台扫码付款"],
    },
]


def verify(path):
    """沿用工作台验收：能播放 + 音视频流齐全。"""
    try:
        sys.path.insert(0, str(ROOT))
        import workbench
        return workbench.verify_video(path)
    except Exception as e:
        return path.exists() and path.stat().st_size > 100000, f"文件 {path.stat().st_size//1048576}MB（验收跳过：{e}）"


def make_script(style, out):
    """按风格替换 #画面= 意图词，生成该版的临时文案。"""
    raw = SCRIPT.read_text(encoding="utf-8")
    new_lines = []
    body_i = -1  # 正文句计数：文案是「#画面= 行 + 正文行」成对，只在 #画面= 行计数
    for ln in raw.splitlines():
        m = re.match(r"^\s*#画面=(.+)$", ln)
        if m:
            body_i += 1
            repl = style["lines"][body_i] if body_i < len(style["lines"]) else None
            if repl:
                ln = "#画面=" + repl
        new_lines.append(ln)
    out.write_text("\n".join(new_lines) + "\n", encoding="utf-8")
    return out


def main():
    clips = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "vlog/clips"
    n = int(sys.argv[2]) if len(sys.argv) > 2 else 3
    n = max(1, min(n, len(STYLES)))
    if not SCRIPT.exists():
        print("[失败] 没有文案 mixcut/script.txt")
        return 1
    if not clips.is_dir():
        print(f"[失败] 素材夹不存在：{clips}")
        return 1

    original_cfg = None
    if SETTINGS.exists():
        try:
            original_cfg = json.loads(SETTINGS.read_text(encoding="utf-8"))
        except Exception:
            pass
    original_script = SCRIPT.read_text(encoding="utf-8")

    print(f"[批量出片] 素材夹 {clips.name} · {n} 套成套风格（配音+字幕+画面都不同）", flush=True)
    made = []
    try:
        for i, style in enumerate(STYLES[:n], 1):
            print(f"\n===== 第 {i}/{n} 套 · {style['name']} =====", flush=True)
            import config_store
            v = style["voice"]
            config_store.save({
                "voice": {"engine": "melo", "melo_speed": v["speed"],
                          "melo_sdp_ratio": v["sdp"], "melo_noise_scale": v["noise"],
                          "melo_noise_scale_w": v["noise_w"]},
                "subtitle": {"template": style["template"]},
            }, merge=True)

            # 该版专属文案（换画面意图），不改正式 script.txt
            variant_script = TMP / f"batch_script_{i}.txt"
            make_script(style, variant_script)
            print(f"[画面] {style['name']} 的素材搭配已切换", flush=True)

            env = os.environ.copy()
            env.pop("WB_VOICE_REUSE", None)  # 每版各自配音（韵律不同）
            r = subprocess.run([str(PY), str(ROOT / "mix_with_index.py"),
                                str(variant_script), str(clips), "shunxu"],
                               cwd=str(ROOT), env=env)
            # 产物按文案名命名：batch_script_{i}_final.mp4，不是固定 script_final.mp4
            final = TMP / f"batch_script_{i}_final.mp4"
            if r.returncode != 0 or not final.exists():
                print(f"[跳过] 第 {i} 版出片失败（返回码 {r.returncode}，产物 {final.name}），继续下一版", flush=True)
                continue
            good, msg = verify(final)
            if not good:
                print(f"[跳过] 第 {i} 版验收不过：{msg}", flush=True)
                continue

            ts = time.strftime("%Y%m%d_%H%M%S")
            dst = PROJ / f"{ts}_批量{i}_{style['name']}.mp4"
            seq = 2
            while dst.exists():
                dst = PROJ / f"{ts}_批量{i}_{style['name']}_{seq}.mp4"
                seq += 1
            PROJ.mkdir(exist_ok=True)
            shutil.copy2(str(final), str(dst))
            for suffix in ("_无字幕.mp4", "_镜头表.json"):
                side = final.with_name(final.stem + suffix)
                if side.is_file():
                    shutil.copy2(str(side), str(dst.with_name(dst.stem + suffix)))
            print(f"[完成] {dst.name} · {msg}", flush=True)

            try:
                import project_log
                folder = clips.resolve().relative_to(ROOT.resolve()).as_posix()
                project_log.append(dst.name, "批量出多版", folder=folder,
                                   params={"版本": i, "风格": style["name"],
                                           "字幕": style["template"], "语速": v["speed"],
                                           "总版数": n})
            except Exception as e:
                print(f"[记录跳过] {e}", flush=True)
            made.append(dst.name)
    finally:
        # 恢复原配置和正式文案，不影响手动出片
        if original_cfg is not None:
            SETTINGS.write_text(json.dumps(original_cfg, ensure_ascii=False, indent=2), encoding="utf-8")
        SCRIPT.write_text(original_script, encoding="utf-8")
        print("[恢复] 原来的音色/字幕配置和正式文案已还原", flush=True)

    print(f"\n[批量完成] 共出 {len(made)} 套风格：", flush=True)
    for name in made:
        print(f"  · {name}", flush=True)
    return 0 if made else 1


if __name__ == "__main__":
    sys.exit(main())
