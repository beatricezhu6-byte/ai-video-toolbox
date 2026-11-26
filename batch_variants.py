# -*- coding: utf-8 -*-
"""批量出多版：同一份素材 + 文案，一次出 N 个不同字幕风格的版本供挑选。

只用现成能力：每版换一个字幕模板，其余完全一致。零额外下载、不改素材。
跑完恢复原来的字幕配置，不影响手动出片。

用法: python batch_variants.py <clips_dir> [n]
"""
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).parent
PY = ROOT / ".venv/Scripts/python.exe"
SCRIPT = ROOT / "mixcut/script.txt"
FINAL = ROOT / "mixcut/script_final.mp4"
PROJ = ROOT / "projects"
SETTINGS = ROOT / "settings.json"

# 客户挑版本，用最有区分度的几套（经典→促销→干货→商务）
TEMPLATES = ["经典大字", "探店促销", "知识干货", "商务简约", "情感金句", "文艺清新"]


def verify(path):
    """沿用工作台验收：能播放 + 音视频流齐全。"""
    try:
        sys.path.insert(0, str(ROOT))
        import workbench
        return workbench.verify_video(path)
    except Exception as e:
        return path.exists() and path.stat().st_size > 100000, f"文件 {path.stat().st_size//1048576}MB（验收跳过：{e}）"


def main():
    clips = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "vlog/clips"
    n = int(sys.argv[2]) if len(sys.argv) > 2 else 3
    n = max(1, min(n, len(TEMPLATES)))
    if not SCRIPT.exists():
        print("[失败] 没有文案 mixcut/script.txt")
        return 1
    if not clips.is_dir():
        print(f"[失败] 素材夹不存在：{clips}")
        return 1

    original = None
    if SETTINGS.exists():
        try:
            original = json.loads(SETTINGS.read_text(encoding="utf-8"))
        except Exception:
            pass

    print(f"[批量出片] 素材夹 {clips.name} · {n} 个版本 · 字幕模板轮换", flush=True)
    made = []
    # 配音缓存：第 1 版生成后存起来，后续版复用，保证各版只有字幕不同
    voice_cache = ROOT / "_tmp" / "batch_voice_cache"
    try:
        for i, tpl in enumerate(TEMPLATES[:n], 1):
            print(f"\n===== 第 {i}/{n} 版 · 字幕风格「{tpl}」 =====", flush=True)
            # 改字幕模板（合并保存，不碰其它配置）
            import config_store
            config_store.save({"subtitle": {"template": tpl}}, merge=True)

            env = os.environ.copy()
            if i == 1:
                # 第一版：正常生成配音，跑完存进缓存
                if voice_cache.exists():
                    shutil.rmtree(voice_cache)
            else:
                # 后续版：还原缓存配音，让 mix_cut 复用（不再重新合成）
                dst_tmp = ROOT / "_tmp"
                cached_wavs = sorted(voice_cache.glob("a*.wav"))
                for wav in cached_wavs:
                    shutil.copy2(wav, str(dst_tmp / wav.name))
                env["WB_VOICE_REUSE"] = "1"
                print(f"[配音] 复用第一版 {len(cached_wavs)} 段配音（各版画面/声音完全一致）", flush=True)

            r = subprocess.run([str(PY), str(ROOT / "mix_with_index.py"),
                                str(SCRIPT), str(clips), "shunxu"], cwd=str(ROOT), env=env)
            if i == 1 and r.returncode == 0:
                # 只缓存本次文案的配音（a0~a{句数-1}.wav），不混进旧文案残留
                nlines = len([l for l in SCRIPT.read_text(encoding="utf-8").splitlines()
                              if l.strip() and not l.strip().startswith("#")])
                voice_cache.mkdir(parents=True, exist_ok=True)
                kept = 0
                for k in range(nlines):
                    wav = ROOT / "_tmp" / f"a{k}.wav"
                    if wav.is_file():
                        shutil.copy2(wav, str(voice_cache / wav.name))
                        kept += 1
                print(f"[配音缓存] 已存 {kept}/{nlines} 段", flush=True)
            if r.returncode != 0 or not FINAL.exists():
                print(f"[跳过] 第 {i} 版出片失败（返回码 {r.returncode}），继续下一版", flush=True)
                continue
            good, msg = verify(FINAL)
            if not good:
                print(f"[跳过] 第 {i} 版验收不过：{msg}", flush=True)
                continue

            ts = time.strftime("%Y%m%d_%H%M%S")
            dst = PROJ / f"{ts}_批量{i}_{tpl}.mp4"
            seq = 2
            while dst.exists():
                dst = PROJ / f"{ts}_批量{i}_{tpl}_{seq}.mp4"
                seq += 1
            PROJ.mkdir(exist_ok=True)
            shutil.copy2(str(FINAL), str(dst))
            # 无字幕版、镜头表一起归档，和单条出片一致
            for suffix in ("_无字幕.mp4", "_镜头表.json"):
                side = FINAL.with_name(FINAL.stem + suffix)
                if side.is_file():
                    shutil.copy2(str(side), str(dst.with_name(dst.stem + suffix)))
            print(f"[完成] {dst.name} · {msg}", flush=True)

            try:
                import project_log
                _folder = clips.resolve().relative_to(ROOT.resolve()).as_posix()
                project_log.append(dst.name, "批量出多版", folder=_folder,
                                   params={"版本": i, "字幕风格": tpl, "总版数": n})
            except Exception as e:
                print(f"[记录跳过] {e}", flush=True)
            made.append(dst.name)
    finally:
        # 无论成功失败都恢复原配置，不影响手动出片
        if original is not None:
            SETTINGS.write_text(json.dumps(original, ensure_ascii=False, indent=2), encoding="utf-8")
            print("[配置] 已恢复原来的字幕设置", flush=True)

    print(f"\n[批量完成] 共出 {len(made)} 版：", flush=True)
    for name in made:
        print(f"  · {name}", flush=True)
    return 0 if made else 1


if __name__ == "__main__":
    sys.exit(main())
