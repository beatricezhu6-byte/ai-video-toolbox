# -*- coding: utf-8 -*-
"""生成 static/字幕模板样张.png —— 6 个字幕模板的真实视觉效果对照图。
改模板配置后重跑本脚本即可刷新样张。"""
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).parent
FONT = {
    "Microsoft YaHei": "C:/Windows/Fonts/msyhbd.ttc",
    "KaiTi": "C:/Windows/Fonts/simkai.ttf",
    "SimHei": "C:/Windows/Fonts/simhei.ttf",
    "SimSun": "C:/Windows/Fonts/simsun.ttc",
}


def rgb(ass_hex):
    """ASS &HAABBGGRR -> (R,G,B)"""
    h = ass_hex.replace("&H", "").replace("&h", "")
    # &H AA BB GG RR -> 去掉 AA，取 BB GG RR
    b, g, r = int(h[2:4], 16), int(h[4:6], 16), int(h[6:8], 16)
    return (r, g, b)


# (模板名, 字体, 字号, 主色, 关键词色, 描边色, 描边宽, 示例句, 关键词, 样式, 用途)
ROWS = [
    ("经典大字", "Microsoft YaHei", 46, "&H00FFFFFF", "&H000000FF", (0, 0, 0), 4,
     "这家店的拿铁真的绝了", "拿铁", "normal", "口播/vlog万能·已验证"),
    ("探店促销", "Microsoft YaHei", 46, "&H00000000", "&H000000FF", (255, 210, 0), 0,
     "限时5折仅限今天", "5折", "box", "价格/促销/折扣"),
    ("知识干货", "Microsoft YaHei", 44, "&H00FFFFFF", "&H0000FFFF", (0, 0, 0), 3,
     "三步搞定字幕高亮", "字幕", "normal", "教程/干货/步骤"),
    ("情感金句", "KaiTi", 48, "&H00FFFFFF", "&H0060A0FF", (0, 0, 0), 3,
     "城市的夜晚藏着故事", "夜晚", "normal", "情绪/金句/叙事"),
    ("商务简约", "SimHei", 44, "&H00FFFFFF", "&H0000FFFF", (0, 0, 0), 3,
     "本期干货建议收藏", "干货", "normal", "商务/知识/访谈"),
    ("文艺清新", "SimSun", 46, "&H00FFFFFF", "&H00FF80FF", (0, 0, 0), 2,
     "慢下来感受生活", "生活", "normal", "文艺/生活/慢节奏"),
]

W, CH, HEAD = 760, 210, 76
H = HEAD + CH * len(ROWS)
img = Image.new("RGB", (W, H), (30, 28, 26))  # 暖棕深底
d = ImageDraw.Draw(img)

title_font = ImageFont.truetype("C:/Windows/Fonts/msyhbd.ttc", 30)
sub_font = ImageFont.truetype("C:/Windows/Fonts/msyh.ttc", 17)
name_font = ImageFont.truetype("C:/Windows/Fonts/msyhbd.ttc", 20)

d.text((24, 16), "字幕模板样张", font=title_font, fill=(240, 230, 218))
d.text((240, 28), "选中模板 → 出片即套用（示例画面为暗色夜景模拟）", font=sub_font, fill=(170, 158, 146))

for i, (name, fontname, size, base, kw, outline_c, ow, sentence, keyword, style, use) in enumerate(ROWS):
    top = HEAD + i * CH
    # 模拟视频帧：上暗下略亮的夜景渐变
    for y in range(CH):
        t = y / CH
        c = (int(26 + 26 * t), int(30 + 24 * t), int(38 + 20 * t))
        d.line([(16, top + y), (W - 16, top + y)], fill=c)
    # 几点灯光点缀，模拟夜景但不干扰字幕
    for (lx, ly, r) in [(120, 40, 3), (640, 70, 2), (500, 30, 2), (250, 60, 2)]:
        d.ellipse([lx - r, top + ly - r, lx + r, top + ly + r], fill=(90, 86, 72))
    # 标签
    d.rounded_rectangle([20, top + 12, 300, top + 46], radius=8, fill=(58, 48, 40))
    d.text((30, top + 17), f"{i+1}. {name}", font=name_font, fill=(235, 222, 205))
    d.text((312, top + 20), use, font=sub_font, fill=(150, 140, 128))

    font = ImageFont.truetype(FONT[fontname], size)
    base_rgb, kw_rgb = rgb(base), rgb(kw)
    # 字幕底部居中，位置按安全区 24%
    parts = sentence.split(keyword)
    segs = []
    if parts[0]:
        segs.append((parts[0], base_rgb))
    segs.append((keyword, kw_rgb))
    if len(parts) > 1 and parts[1]:
        segs.append((parts[1], base_rgb))
    total = sum(d.textlength(s, font=font) for s, _ in segs)
    x = (W - total) / 2
    baseline = top + int(CH * 0.68)

    if style == "box":
        pad = 12
        d.rectangle([x - pad, baseline - 4, x + total + pad, baseline + size + 6], fill=(255, 210, 0))
    for s, col in segs:
        d.text((x, baseline), s, font=font, fill=col,
               stroke_width=ow if style != "box" else 0,
               stroke_fill=outline_c if style != "box" else col)
        x += d.textlength(s, font=font)
    # 卡片分隔线
    d.line([(16, top + CH - 1), (W - 16, top + CH - 1)], fill=(58, 52, 46))

out = ROOT / "static" / "字幕模板样张.png"
img.save(out)
print("OK", out, img.size)
