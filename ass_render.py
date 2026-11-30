# -*- coding: utf-8 -*-
"""用 Whisper 字级时间戳 + ASS 卡拉OK 标签，烧录专业级逐字高亮字幕。
供 mix_cut.py 调用；也可单独测试。
"""
import os
import subprocess
import glob
from pathlib import Path

import env_boot  # 统一配好 ffmpeg PATH（Whisper 内部 subprocess 要用）
import whisper
import re
import 字幕样式配置 as cfg

# 带 libass 的 ffmpeg（优先用完整版）
_FFMPEG = None
def get_ffmpeg():
    global _FFMPEG
    if _FFMPEG and os.path.exists(_FFMPEG):
        return _FFMPEG
    here = Path(__file__).parent
    full = here / "ffmpeg_libass.exe"
    if full.exists():
        _FFMPEG = str(full)
    else:
        _FFMPEG = glob.glob(str(here / ".venv/Lib/site-packages/imageio_ffmpeg/binaries/ffmpeg*.exe"))[0]
    return _FFMPEG

_model = None
def get_model():
    global _model
    if _model is None:
        _model = whisper.load_model("tiny", device="cpu")
    return _model

# 默认场景配置（实际由 字幕样式配置.py 按 #场景=xxx 决定）
FONT = "Microsoft YaHei"
FONT_SIZE = 56
MIN_FONT = 26
MAX_LINE_CHARS = 30
HL_COLOR = "&H0000FFFF"  # ASS 高亮色（BGR）
BASE_COLOR = "&H00FFFFFF"
OUTLINE = 4
SHADOW = 2
BOLD = -1


def time_to_ass(t):
    """秒 -> ASS 时间 H:MM:SS.cc。先按百分秒取整再分解，
    避免 59.999 四舍五入成 0:00:60.00（ASS 非法时间）。"""
    cs = int(round(max(0.0, float(t)) * 100))   # 总百分秒
    h, cs = divmod(cs, 360000)
    m, cs = divmod(cs, 6000)
    s, c = divmod(cs, 100)
    return f"{h}:{m:02d}:{s:02d}.{c:02d}"


def parse_marked(text):
    """解析文案里的【关键词】标记。
    返回 (纯文本, 关键词字符下标集合)。
    例：'欢迎来到【智灵泉】' -> ('欢迎来到智灵泉', {4,5,6,7})
    """
    plain, kw_idx, i = [], set(), 0
    for m in re.finditer(r"【(.+?)】", text):
        # 标记前的普通文字
        before = text[i:m.start()]
        for ch in before:
            plain.append(ch); i += 1
        # 关键词部分
        kw = m.group(1)
        for ch in kw:
            plain.append(ch)
            kw_idx.add(len(plain) - 1)
            i += 1
        i += 2  # 跳过【】
    for ch in text[i:]:
        plain.append(ch)
    return "".join(plain), kw_idx


def get_word_timestamps(audio_path, text):
    """用 Whisper 拿字级时间戳，返回 [(字, 开始秒, 结束秒)]。"""
    r = get_model().transcribe(audio_path, language="zh", word_timestamps=True,
                               fp16=False, initial_prompt=text)
    words = []
    for seg in r["segments"]:
        for w in seg.get("words", []):
            ch = w["word"].strip()
            if ch:
                words.append((ch, w["start"], w["end"]))
    return words


def align_text_to_time(plain, words):
    """把原文的每个字对齐到 Whisper 的时间轴上。
    Whisper 识别的字可能有错字/繁简/标点差异，不能直接用它显示。
    这里只用它的时间信息，显示的永远是原文 plain。
    返回 [(字, 开始, 结束, 是否关键词下标)]，标点跟前一个字走不单独计时。
    """
    # 发音字（去掉标点空白）——用来和 whisper 时间一一对齐
    punct = "，。！？、；：,.!?;: 　"
    speak_chars = [i for i, c in enumerate(plain) if c not in punct]
    # whisper 的每个 word 展开成单字时间 [(字,start,end)]
    wt = []
    for text, s, e in words:
        chars = [c for c in text if c not in punct]
        if not chars:
            continue
        # word 内多个字平分这个 word 的时间
        step = (e - s) / len(chars)
        for k, c in enumerate(chars):
            wt.append((s + k * step, s + (k + 1) * step))
    if not wt:
        return []

    # 原文发音字数 vs whisper 字数：按序号对应，多的按比例补
    n = len(speak_chars)
    m = len(wt)
    def time_of(j):                       # 第 j 个发音字的时间
        if m == 0:
            return (0, 0)
        idx = min(int(j * m / max(n, 1)), m - 1)
        return wt[idx]

    result = [(c, 0, 0, i) for i, c in enumerate(plain)]
    speak_i = -1
    for i, c in enumerate(plain):
        if c in punct:
            # 标点：并入前一个发音字的结束时间，不单独占时
            if speak_i >= 0:
                s, e = time_of(speak_i)
                result[i] = (c, s, e, i)
            continue
        speak_i += 1
        s, e = time_of(speak_i)
        result[i] = (c, s, e, i)
    return result


_PUNCT = "，。！？、；：,.!?;: 　"


_SOFT_BREAK = "，、；：,.!?;:"   # 句内软断点（逗号等）
_HARD_BREAK = "。！？!?"        # 硬断点（句号等）


def _kw_blocks(kw_idx):
    """把关键词下标集合切成连续块 [(首,尾),...]。
    kw_idx 是 parse_marked 返回的『关键词每个字』的下标，例如
    『帮忙换【收款码】真的方便』 -> {3,4,5} -> [(3,5)]。
    """
    blocks = []
    for k in sorted(kw_idx):
        if blocks and k == blocks[-1][1] + 1:
            blocks[-1] = (blocks[-1][0], k)
        else:
            blocks.append((k, k))
    return blocks


def _word_boundaries(text):
    """用 jieba 分词，返回可作为切点的字符下标集合（每个词的结束位置+1）。
    这样硬切时不会把『清清楚楚』『更好做』这类词劈成两半。
    jieba 不可用时降级为空集（退回原行为）。"""
    try:
        import jieba
        bounds = set()
        pos = 0
        for w in jieba.cut(text):
            pos += len(w)
            bounds.add(pos)
        return bounds
    except Exception:
        return set()


def _safe_cut(seq, cut, lo, char_pos, kw_idx, word_bounds=None):
    """硬切点防劈关键词。

    判据：切点右侧第一个字在纯文本里的下标 boundary。若某个关键词块
    [kmin,kmax] 满足 kmin < boundary <= kmax，说明切点正好劈在词中间
    （如『收款 / 码』『流 / 水』）。此时把整个词块推到下一行；
    词块已经在行首推不动，就整块留在当前行。

    对『只标了首字』的旧调用也兼容：首字块 (k,k) 的边界判定会让切点
    退到首字之前，不会把首字单独留在上一行。
    """
    if not kw_idx or cut <= lo or cut >= len(seq):
        return cut
    boundary = char_pos[cut]           # 切点右侧第一个字的纯文本下标
    for kmin, kmax in _kw_blocks(kw_idx):
        if kmin < boundary <= kmax:
            # 词块被劈开。找块首字在本行 seq 里的位置
            start = next((p for p in range(lo, len(seq))
                          if char_pos[p] == kmin), None)
            if start is not None and start > lo:
                return start           # 整块推到下一行
            # 块首就是行首，退不动 -> 整块留本行，切点推到块尾之后
            end = next((p for p in range(lo, len(seq))
                        if char_pos[p] == kmax), None)
            if end is not None and end + 1 < len(seq):
                return end + 1
    # 词边界保护：切点若落在词中间，往前挪到最近的 jieba 词边界，
    # 避免把"清清楚楚""更好做"劈开（普通词也要保护，不只是【】关键词）。
    if word_bounds:
        boundary = char_pos[cut] if cut < len(char_pos) else None
        if boundary is not None and boundary not in word_bounds:
            for p in range(cut - 1, lo, -1):
                cp = char_pos[p] if p < len(char_pos) else None
                if cp in word_bounds and p - lo >= 1:
                    return p
    return cut


def split_into_cues(aligned, cap, max_lines=2, kw_idx=None):
    """把整句按语义切成多条字幕(cue)，每条最多 max_lines 行、每行<=cap字。
    字号保持不变——长句靠多出几条字幕解决，绝不缩字号硬塞。
    硬切（范围内没标点）时绝不劈开【关键词】——把切点退到关键词之前。
    返回 [(items, [line1, line2...]), ...]。
    """
    kw_idx = kw_idx or set()
    # 关键词连同它后面的字是"不可拆块"；用每个字符的下标判断
    char_pos = []       # aligned 里的位置 -> 该字符在 plain 的下标
    for pos, it in enumerate(aligned):
        char_pos.append(it[3] if len(it) > 3 else pos)
    total = len(aligned)
    plain_text = "".join(it[0] for it in aligned)
    word_bounds = _word_boundaries(plain_text)   # jieba 词边界，防劈普通词
    # ---- 第一步：先按"语义块"切分（硬标点断句 > 软标点短语），不劈词 ----
    # 每条 cue 是一个语义块；块太长再按 cap 细切。这样短句（"一张码，全搞定！"）
    # 不会被硬拆成"一张码，/全搞定！"，"每万元手续费清清楚楚"也不会被劈成两半。
    blocks = []           # list of aligned 切片
    i = 0
    while i < total:
        limit = min(i + cap, total)          # cap 是按屏宽算的硬上限，不能放宽（会溢出）
        # 先找范围内最靠后的硬标点（。！？）
        hard = -1
        for j in range(limit - 1, i, -1):
            if aligned[j][0] in _HARD_BREAK:
                hard = j + 1
                break
        if hard > i:
            cut = hard
        else:
            # 没硬标点：找软标点（，、；：）
            soft = -1
            for j in range(limit - 1, i, -1):
                if aligned[j][0] in _SOFT_BREAK:
                    soft = j + 1
                    break
            cut = soft if soft > i else limit
        cut = _safe_cut(aligned, cut, i, char_pos, kw_idx, word_bounds)
        if cut <= i:
            cut = min(i + cap, total)
        blocks.append(aligned[i:cut])
        i = cut

    # ---- 第二步：短尾前并，避免"全覆盖！""方便！"这种短词孤立成条 ----
    # 单行(max_lines=1)模式：合并后必须 <=cap，否则这一行放不下，
    # cues 构建的兜底会把溢出的字硬塞回同一行，画面右侧直接裁字。
    # 多行模式才允许 cap+2 的弹性（多出的字能落到第二行）。
    merge_cap = cap if max_lines <= 1 else cap + 2
    if len(blocks) >= 2 and len(blocks[-1]) <= 4 and len(blocks[-2]) + len(blocks[-1]) <= merge_cap:
        blocks[-2] = blocks[-2] + blocks[-1]
        blocks.pop()

    # 保险：任何块若仍超过 cap（关键词块跨界等边界情况），按 cap 再硬切一次。
    # 保证单行模式下每行都放得下，绝不让字溢出被画面边缘裁掉。
    fixed = []
    for b in blocks:
        while len(b) > cap:
            # 保险硬切也不能劈开【关键词】：用 _safe_cut 带本块真实下标。
            # 以前这里 b[:cap] 纯按字数切，若 _safe_cut 把切点推到块尾导致超 cap，
            # 就会正好劈在关键词中间（P1-8）。
            b_pos = [it[3] if len(it) > 3 else j for j, it in enumerate(b)]
            cut = _safe_cut(b, cap, 0, b_pos, kw_idx)
            if cut <= 0 or cut >= len(b):
                cut = cap
            fixed.append(b[:cut]); b = b[cut:]
        if b:
            fixed.append(b)
    blocks = fixed

    cues = []
    for block in blocks:
        # 块内断成 <=max_lines 行
        lines = []
        for _ in range(max_lines):
            if not block:
                break
            if len(block) <= cap:
                lines.append(block); block = []; break
            cut2 = -1
            for j in range(cap - 1, 0, -1):
                if block[j][0] in _SOFT_BREAK or block[j][0] in _HARD_BREAK:
                    cut2 = j + 1
                    break
            if cut2 <= 0:
                cut2 = cap
            # block 是 aligned 的一个切片；块内词边界按块文本重算，避免全文下标错位
            block_bounds = _word_boundaries("".join(it[0] for it in block))
            cut2 = _safe_cut(block, cut2, 0,
                             [it[3] if len(it) > 3 else k for k, it in enumerate(block)],
                             kw_idx, block_bounds)
            lines.append(block[:cut2]); block = block[cut2:]
        if block and lines:            # 兜底：剩余并进最后行
            lines[-1] = lines[-1] + block
        # 行首标点挪回上一行
        for k in range(1, len(lines)):
            while lines[k] and lines[k][0][0] in _PUNCT and lines[k - 1]:
                lines[k - 1].append(lines[k].pop(0))
        lines = [ln for ln in lines if ln]
        if lines:
            cues.append(([it for ln in lines for it in ln], lines))
    return cues


def render_line(items, kw_idxs, style, base, hl, kw_color, bold, box_kw=None):
    """渲染一行字幕，返回 ASS 文本片段。kw_idxs 为本行要高亮的关键词下标集合（整个词的每个字）。
    box_kw 给了就替换 box 玩法的关键词色（品牌配色用）。"""
    # 内联 \b 必须显式 1/0，不能用 -1（内联 \b-1 是切换语义，会残留到下一条 Dialogue）
    bold_inline = 1 if bold else 0
    out = []
    for ch, s, e, idx in items:
        dur = max(1, int(round((e - s) * 100)))
        safe = ch.replace("{", "(").replace("}", ")")
        is_kw = idx in kw_idxs
        # 关键词只变色+加粗，不做任何缩放：
        # 横向\fscx会把字拉扁变形、纵向\fscy会抬高基线导致高低不齐。
        # 红+粗已经够醒目，不变形、不影响对齐。
        if style == "bold-center":
            out.append(("{\\c" + kw_color + "\\b1}" + safe +
                        "{\\c" + base + "\\b" + str(bold_inline) + "}")
                       if is_kw else safe)
        elif style == "word-highlight":
            if is_kw:
                out.append("{\\c" + kw_color + "\\b1}" + safe +
                           "{\\c" + base + "\\b" + str(bold_inline) + "}")
            else:
                out.append("{\\k" + str(dur) + "}" + safe)
        elif style == "karaoke":
            if is_kw:
                out.append("{\\2c" + kw_color + "\\kf" + str(dur) + "}"
                           "{\\c" + kw_color + "\\b1}" + safe +
                           "{\\c" + base + "\\2c" + hl + "\\b" + str(bold_inline) + "}")
            else:
                out.append("{\\kf" + str(dur) + "}" + safe)
        elif style == "box":
            if is_kw:
                out.append("{\\c" + (box_kw or cfg.BOX_KW_FG) + "\\b1}" + safe +
                           "{\\c" + cfg.BOX_FG + "\\b0}")
            else:
                out.append(safe)
        else:
            out.append(safe)
    return "".join(out)


def hex_to_ass(color, default=None):
    """#RRGGBB -> ASS &HAABBGGRR（BGR 顺序）。无效返回 default。"""
    if not color:
        return default
    m = re.fullmatch(r"#?([0-9a-fA-F]{6})", str(color).strip())
    if not m:
        return default
    h = m.group(1)
    r, g, b = h[0:2], h[2:4], h[4:6]
    return "&H00" + b + g + r


def _brand_colors():
    """读品牌配色。返回 (kw_color, hl_color) 或 (None, None)。
    只有 settings.json 里 brand.enabled=true 才生效，默认不改变任何现有片子。"""
    try:
        import config_store
        b = config_store.load().get("brand", {})
        if not b.get("enabled"):
            return None, None
        kw = hex_to_ass(b.get("color"), None)       # 主色 -> 关键词色
        hl = hex_to_ass(b.get("color2"), None)      # 辅助色 -> 逐字高亮
        return kw, hl
    except Exception:
        return None, None


def build_ass(words, line_start, video_w=1280, video_h=720,
              scene=None, kw_idx=None, plain=None, style=None, template=None,
              style_override=None, scene_override=None):
    """生成 ASS 字幕：成品模板 / 4 种风格 + 场景配色 + 安全区 + 断行规则。
    template 给了就用模板的完整配置（覆盖 scene/style/关键词色）。
    style_override/scene_override 是文案里 #玩法=/#场景= 的显式单条覆盖，优先于模板。
    品牌配色启用时覆盖关键词色和高亮色（客户 logo 主色）。"""
    # 显式覆盖也要过白名单，防止绕过 mix_cut 直接调用时非法值落错风格
    if style_override and style_override not in cfg.STYLES:
        style_override = None
    if scene_override and scene_override not in cfg.SCENES:
        scene_override = None
    kw_color = cfg.KEYWORD_COLOR
    if template and template in cfg.TEMPLATES:
        t = cfg.get_template(template)
        sc = dict(t)
        # 显式 #玩法= 单条覆盖优先于模板的 style（其余字体/配色仍随模板成套）
        style = style_override or t["style"]
        kw_color = t.get("kw_color", kw_color)
        # 显式 #场景= 单条覆盖：模板场景下叠该场景配色
        if scene_override and scene_override in cfg.SCENES:
            sc.update({k: v for k, v in cfg.SCENES[scene_override].items() if k != "style"})
    else:
        sc = cfg.get_scene(scene_override) if scene_override else (scene or cfg.get_scene(None))
        style = style_override or style or sc.get("style") or cfg.DEFAULT_STYLE
    if style not in cfg.STYLES:
        style = cfg.DEFAULT_STYLE
    kw_idx = kw_idx or set()

    # 客户品牌配色覆盖（默认关闭，开了才生效）
    b_kw, b_hl = _brand_colors()
    if b_kw:
        kw_color = b_kw
        sc = dict(sc)
        if b_hl:
            sc["hl_color"] = b_hl
    # box 玩法关键词色用品牌色；没开品牌色就传 None（沿用原红字）
    box_kw_color = b_kw

    font = sc["font"]; base = sc["base_color"]; hl = sc["hl_color"]
    outline = sc["outline"]; shadow = sc["shadow"]; bold = sc.get("bold", -1)
    vertical = video_h > video_w

    # 字号放大：抖音/小红书实践字幕"偏大"。
    # 竖屏720宽若放大到~89，一行仅容5字，句子被切成一堆碎条且长行溢出被裁；
    # 降到~70（约占屏宽9.7%）一行7字，断句自然又不溢出，仍是探店大字观感。
    factor = 1.25 if vertical else 1.45
    max_size = int(sc["size"] * factor)
    min_size = int(sc["min_size"] * factor)

    # 平台安全区：底部避让 + 左右等边距（必须相等，否则底部居中会偏）。
    # 左右边距对称取 right 比例，字幕真正的水平居中；底部按 bottom 比例避平台UI。
    safe = cfg.get_safe(vertical)
    margin_v = int(video_h * safe["bottom"])
    margin_l = margin_r = int(video_w * safe["right"])
    usable_w = video_w - margin_l - margin_r

    # box 用 BorderStyle=3 画色块底；其余用普通描边
    if style == "box":
        primary, secondary = cfg.BOX_FG, cfg.BOX_BG
        # libass 的 BorderStyle=3 用 OutlineColour 当色块底色
        border_style, outline_color, back, outline = 3, cfg.BOX_BG, cfg.BOX_BG, 1
    else:
        primary, secondary = base, hl
        border_style, outline_color, back = 1, "&H00000000", "&H80000000"

    ass = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {video_w}
PlayResY: {video_h}
WrapStyle: 2
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,{font},{max_size},{primary},{secondary},{outline_color},{back},{bold},0,0,0,100,100,0,0,{border_style},{outline},{shadow},2,{margin_l},{margin_r},{margin_v},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    if not words:
        return ass

    source = plain if plain else "".join(w[0] for w in words)
    aligned = align_text_to_time(source, words)
    if not aligned:
        return ass

    # 字号固定为目标大字号，不再往下降（长句靠多切几条字幕解决）
    fs = max_size
    from PIL import ImageFont
    fp = {"Microsoft YaHei": "msyhbd.ttc", "SimHei": "simhei.ttf",
          "KaiTi": "simkai.ttf", "SimSun": "simsunb.ttf",
          "FangSong": "simfang.ttf"}.get(font, "msyhbd.ttc")
    font_path = "C:/Windows/Fonts/" + fp
    def char_w(size):
        try:
            return ImageFont.truetype(font_path, size).getlength("永")
        except Exception:
            return float(size)
    cw = char_w(fs)
    cap = max(4, int(usable_w / cw))          # 目标字号下一行能放几个字
    cap = min(cap, cfg.MAX_CHARS_PER_LINE)    # 硬上限 14 字

    cues = split_into_cues(aligned, cap, cfg.MAX_LINES, kw_idx=kw_idx)
    pop = "\\t(0,200,\\fscx108)\\t(200,400,\\fscx100)" \
        if style in ("karaoke", "word-highlight") else ""

    # 先算每条 cue 的原始时间，再消除相邻重叠：
    # 字级时间戳对齐有误差，相邻 cue 的 end/start 会重叠（如上一条3.44、下一条3.18）。
    # 两条同时显示时 libass 会把它们错开排布，看着像"一句比另一句高一行"。
    # 修法：每条 start 不早于上一条 end；每条 end 不晚于下一条 start。
    spans = []
    for cue_items, _ in cues:
        s = min(it[1] for it in cue_items)
        e = max(it[2] for it in cue_items)
        spans.append([s, e])
    for i in range(len(spans)):
        if i > 0 and spans[i][0] < spans[i - 1][1]:
            spans[i][0] = spans[i - 1][1]          # 起点推到上一条结束
        if i < len(spans) - 1 and spans[i][1] > spans[i + 1][0]:
            spans[i][1] = spans[i + 1][0]          # 终点收到下一条开始
        if spans[i][1] - spans[i][0] < 0.2:
            spans[i][1] = spans[i][0] + 0.2        # 太短至少留0.2s可读

    out = []
    for (cue_items, lines), (cstart, cend) in zip(cues, spans):
        rendered_lines = []
        for ln in lines:
            found = {it[3] for it in ln if it[3] in kw_idx}
            # 每行最多高亮 MAX_KEYWORD_PER_LINE 个关键词（用户硬规格）。
            # 手写多个【】时按块保留靠前的，其余字当普通字，不让一行全是红字。
            if found and len(_kw_blocks(found)) > cfg.MAX_KEYWORD_PER_LINE:
                keep = set()
                for kmin, kmax in _kw_blocks(found)[:cfg.MAX_KEYWORD_PER_LINE]:
                    keep |= set(range(kmin, kmax + 1))
                found = keep
            rendered_lines.append(render_line(ln, found,
                                              style, base, hl, kw_color, bold,
                                              box_kw=box_kw_color))
        kara = "\\N".join(rendered_lines)
        out.append(f"Dialogue: 0,{time_to_ass(line_start+cstart)},{time_to_ass(line_start+cend)}"
                   f",Default,,0,0,0,,{{\\fs{fs}\\fad(120,120){pop}}}{kara}")
    return ass + "\n".join(out) + "\n"


def burn(video_path, audio_path, text, line_start, out_path, video_w=1280,
         video_h=720, scene_name=None, style=None, template=None,
         style_override=None, scene_override=None):
    """把一句配音+字幕烧到一段视频上（返回输出路径）。
    text 可含【关键词】标记；scene_name 场景预设；style 玩法风格；template 成品模板。
    style_override/scene_override 是文案里 #玩法=/#场景= 的显式单条覆盖，优先于模板。"""
    plain, kw_idx = parse_marked(text)       # 去掉【】，拿纯文本 + 关键词下标
    scene = cfg.get_scene(scene_name) if scene_name else None
    words = get_word_timestamps(audio_path, plain)
    ass = build_ass(words, line_start, video_w, video_h,
                    scene=scene, kw_idx=kw_idx, plain=plain, style=style,
                    template=template, style_override=style_override,
                    scene_override=scene_override)
    ass_file = Path(out_path).with_suffix(".ass")
    ass_file.write_text(ass, encoding="utf-8")
    # Windows 下 ffmpeg ass 滤镜对绝对路径的冒号敏感：用相对文件名 + cwd 规避
    in_abs = os.path.abspath(video_path)
    out_abs = os.path.abspath(out_path)
    cmd = [get_ffmpeg(), "-y", "-i", in_abs,
           "-vf", f"ass={ass_file.name}",
           "-c:v", "libx264", "-pix_fmt", "yuv420p", "-r", "24",
           "-movflags", "+faststart", "-an", out_abs]
    r = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                       cwd=str(ass_file.parent))
    if not os.path.exists(out_path):
        print("  [ffmpeg烧录失败]", r.stderr.decode("utf-8", "replace")[-300:])
    return out_path


if __name__ == "__main__":
    # 单测：给现有素材烧一句测试字幕
    import sys
    base = Path(__file__).parent
    clip = str(base / "mixcut/clips/01_花朵.mp4")
    audio = str(base / "line0.mp3")
    out = str(base / "ass_test.mp4")
    burn(clip, audio, "第一幕，让我们一起看看大自然中盛开的花朵，感受春天的气息。", 0, out)
    print("输出:", out, os.path.getsize(out) if os.path.exists(out) else "失败")
