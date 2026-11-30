# -*- coding: utf-8 -*-
"""文案成片包装：出片前先给素材文件夹建视觉索引（没有的话），再调 mix_cut。

客户零配置：丢素材+文案，工具自己建索引、自己按画面配镜头，不用手点"建索引"。
索引存在素材文件夹下 .vision_index.json，换素材不会串。

用法: python mix_with_index.py <script.txt> <clips_dir> [mode]
"""
import sys
import subprocess
from pathlib import Path

ROOT = Path(__file__).parent
PY = ROOT / ".venv/Scripts/python.exe"


def main():
    if len(sys.argv) < 3:
        print("用法: python mix_with_index.py <script.txt> <clips_dir> [mode]")
        return 1
    script, clips_dir = Path(sys.argv[1]), Path(sys.argv[2])
    mode = sys.argv[3] if len(sys.argv) > 3 else "shunxu"
    idx = clips_dir / ".vision_index.json"

    # 文案定位体检：招商/分润稿直接拦下，不出片（防止定位跑偏整片报废还没人发现）
    try:
        import qc_script
        _pass, _rep = qc_script.check(script)
        if not _pass:
            print(f"[拦截] {_rep['reason']}")
            print(f"  命中: {', '.join(_rep['dist_hits'])}")
            print("  → 宣传片应写客户卖点，不是招商分润。改好文案再出片。")
            return 2
        print(f"[文案体检] 通过（{_rep['lines']} 句）")
    except Exception as e:
        print("[文案体检跳过]", e)

    # 没有索引就建（CLIP 本地模型已缓存时约 10~20 秒）
    if not idx.exists():
        print(f"[自动建索引] {clips_dir} 还没有视觉索引，先建索引（首次约1分钟）...")
        r = subprocess.run([str(PY), str(ROOT / "vision_index.py"), str(clips_dir),
                            "--out=" + str(idx)], cwd=str(ROOT))
        if r.returncode != 0 or not idx.exists():
            print("[警告] 建索引失败，出片将用文件名匹配（画面自动配对不可用）")
    else:
        print(f"[索引] 复用已有 {idx}")

    # 自动去重：视觉索引抓出的重复素材只留第一段，用硬链接建精选目录（不复制、不占空间）
    # 例外：素材目录里放 .no_dedup 文件就跳过去重——信息图卡片这类素材画面本来就相似
    # （同一套配色+文字排版），CLIP 会误判成重复镜头把关键卡片剔掉，导致 #画面= 找不到文件。
    import os
    import json
    use_dir = clips_dir
    if (clips_dir / ".no_dedup").exists():
        print("[自动去重] 目录带 .no_dedup 标记，跳过（信息图卡片按文件名一一对应）")
        env = os.environ.copy()
        env["WB_VISION_INDEX"] = str(idx)
        return subprocess.run([str(PY), str(ROOT / "mix_cut.py"), str(script),
                               str(clips_dir), mode], cwd=str(ROOT), env=env).returncode
    try:
        data = json.loads(idx.read_text(encoding="utf-8"))
        dups = data.get("duplicates", [])
        drop = {d["b"] for d in dups}   # 每组重复留 a 剔 b
        # 扩展名直接复用 mix_cut 的唯一真相源，避免两处清单漂移漏掉 .webm
        # （以前这里少了 .webm，去重时 .webm 素材整段消失）。
        from mix_cut import VIDEO_EXT
        files = [p for p in clips_dir.iterdir()
                 if p.suffix.lower() in VIDEO_EXT
                 and not p.name.startswith(".")]
        kept = [p for p in files if p.name not in drop]
        if dups and kept:
            import hashlib
            # 目录名带素材清单指纹：同批素材复用同一目录，换素材自动用新目录。
            # 不逐个 unlink 清空、也不硬删除——和 melo_tts 同理，客户素材有重复时每个链接删一次，
            # 反复出片会累计触发沙箱 bulk-delete 保护中断任务；旧目录是硬链接，留着几乎不占空间。
            manifest = "|".join(sorted(p.name for p in kept))
            tag = hashlib.md5(manifest.encode("utf-8")).hexdigest()[:8]
            sel = clips_dir / (".去重精选_" + tag)
            sel.mkdir(exist_ok=True)
            for p in kept:
                dst = sel / p.name
                if not dst.exists():
                    try:
                        os.link(str(p), str(dst))   # 硬链接：同盘瞬间完成
                    except OSError:
                        import shutil
                        shutil.copy2(str(p), str(dst))
            use_dir = sel
            print(f"[自动去重] 剔掉 {len(drop)} 段重复素材，用 {len(kept)} 段精选（原素材没动）")
    except Exception as e:
        print("[自动去重跳过]", e)

    # 带着索引跑 mix_cut（用去重后的目录）
    env = os.environ.copy()
    env["WB_VISION_INDEX"] = str(idx)
    r = subprocess.run([str(PY), str(ROOT / "mix_cut.py"), str(script),
                        str(use_dir), mode], cwd=str(ROOT), env=env)
    return r.returncode


if __name__ == "__main__":
    sys.exit(main())
