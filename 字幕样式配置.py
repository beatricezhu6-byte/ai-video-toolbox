# -*- coding: utf-8 -*-
"""字幕场景预设 + 玩法风格 + 排版安全区配置。

用法：
  文案第一行写 #场景=场景名   -> 决定字体和配色（通用/知识/情感/商务/文艺）
  settings.json 里 subtitle.style -> 决定玩法（bold-center/word-highlight/karaoke/box）
两者自由组合。不写分别默认「通用」+「karaoke」。

场景字段：
  font       : 字体名（ASS 用）
  size       : 基准字号（竖屏会自动放大）
  min_size   : 最小字号（长句缩小下限，竖屏同步放大）
  max_chars  : 单行参考字数（真正的硬上限在 MAX_CHARS_PER_LINE）
  hl_color   : 逐字高亮色（ASS 格式 &HAABBGGRR，注意 BGR 顺序）
  base_color : 未读到的字颜色
  outline    : 描边粗细
  shadow     : 投影
  bold       : 是否粗体 (-1 是 / 0 否)
  style      : 该场景推荐的玩法（settings 里没指定时用）

可选字体（本机已装）：
  微软雅黑 Microsoft YaHei / 黑体 SimHei / 楷体 KaiTi /
  宋体 SimSun / 仿宋 FangSong / 等线 DengXian

颜色速查（ASS &HAABBGGRR，BGR 顺序）：
  白 &H00FFFFFF  亮黄 &H0000FFFF  红 &H000000FF  青蓝 &H00FFC800
  橙 &H0060A0FF  绿 &H0000FF00   粉 &H00FF80FF  金 &H0055BFFF
"""

# ============ 场景预设（字体 + 配色） ============
SCENES = {
    "通用": dict(font="Microsoft YaHei", size=56, min_size=26, max_chars=20,
               hl_color="&H0000FFFF", base_color="&H00FFFFFF",
               outline=4, shadow=2, bold=-1, style="bold-center"),
    "知识": dict(font="Microsoft YaHei", size=54, min_size=26, max_chars=20,
               hl_color="&H0000FFFF", base_color="&H00FFFFFF",
               outline=3, shadow=2, bold=-1, style="word-highlight"),
    "情感": dict(font="KaiTi", size=56, min_size=26, max_chars=20,
               hl_color="&H0060A0FF", base_color="&H00FFFFFF",
               outline=3, shadow=2, bold=0, style="karaoke"),
    "商务": dict(font="SimHei", size=52, min_size=24, max_chars=20,
               hl_color="&H0000FFFF", base_color="&H00FFFFFF",
               outline=4, shadow=2, bold=-1, style="bold-center"),
    "文艺": dict(font="SimSun", size=54, min_size=26, max_chars=20,
               hl_color="&H00FF80FF", base_color="&H00FFFFFF",
               outline=3, shadow=1, bold=0, style="bold-center"),
}
DEFAULT_SCENE = "通用"

# ============ 玩法风格 ============
STYLES = {
    "bold-center":    "经典大字：白字黑边、底部居中（口播/vlog 最稳）",
    "word-highlight": "逐词高亮：念到变黄、念完回白（教程/干货）",
    "karaoke":        "卡拉OK：当前字放大变色并保留（情绪/金句）",
    "box":            "色块字：黄底黑字、关键词红底（促销/探店价格）",
}
DEFAULT_STYLE = "karaoke"

# ============ 成品字幕模板 ============
# 一个模板 = 字体+字号+配色+描边+玩法+关键词色，工作台下拉选一个直接用。
# 每个字段都是完整配置，选模板后所有视频统一套用，不用逐个调参数。
# kw_color 单独存，build_ass 从模板读（不写死红色）。
TEMPLATES = {
    "经典大字": dict(desc="白字黑边红关键词，底部居中·口播/vlog万能（已验证）",
        font="Microsoft YaHei", size=56, min_size=26, outline=4, shadow=2, bold=-1,
        base_color="&H00FFFFFF", hl_color="&H0000FFFF", kw_color="&H000000FF",
        style="bold-center"),
    "探店促销": dict(desc="黄底黑字色块+红关键词·价格/促销/折扣",
        font="Microsoft YaHei", size=56, min_size=26, outline=4, shadow=2, bold=-1,
        base_color="&H00000000", hl_color="&H0000FFFF", kw_color="&H000000FF",
        style="box"),
    "知识干货": dict(desc="白字+念到变黄逐词高亮·教程/干货/步骤",
        font="Microsoft YaHei", size=54, min_size=26, outline=3, shadow=2, bold=-1,
        base_color="&H00FFFFFF", hl_color="&H0000FFFF", kw_color="&H000000FF",
        style="word-highlight"),
    "情感金句": dict(desc="楷体+卡拉OK逐字变色·情绪/金句/叙事",
        font="KaiTi", size=56, min_size=26, outline=3, shadow=2, bold=0,
        base_color="&H00FFFFFF", hl_color="&H0060A0FF", kw_color="&H0060A0FF",
        style="karaoke"),
    "商务简约": dict(desc="黑体白字细边+黄关键词·商务/知识/访谈",
        font="SimHei", size=52, min_size=24, outline=3, shadow=2, bold=-1,
        base_color="&H00FFFFFF", hl_color="&H0000FFFF", kw_color="&H0000FFFF",
        style="bold-center"),
    "文艺清新": dict(desc="宋体细边+粉关键词·文艺/生活/慢节奏",
        font="SimSun", size=54, min_size=26, outline=2, shadow=1, bold=0,
        base_color="&H00FFFFFF", hl_color="&H00FF80FF", kw_color="&H00FF80FF",
        style="bold-center"),
}
DEFAULT_TEMPLATE = "经典大字"


def get_template(name):
    return TEMPLATES.get(name) or TEMPLATES[DEFAULT_TEMPLATE]

# ============ 排版硬规则 ============
MAX_CHARS_PER_LINE = 14   # 每行最多 14 个汉字（1080 宽一行）
MAX_LINES = 1             # 字幕只显示一行（用户要求）；长句切成多条依次出现
MAX_KEYWORD_PER_LINE = 1  # 每行最多高亮 1 个关键词

# ============ 平台安全区（比例） ============
# 横竖屏统一同一套位置和方位（用户要求格式位置一样）。
# 统一用竖屏标准：底部避让平台UI、右侧避按钮；对齐方位在 ass_render 里统一底部居中(Alignment=2)。
SAFE = dict(bottom=0.24, right=0.15, top=0.08)
SAFE_VERTICAL = SAFE
SAFE_HORIZONTAL = SAFE

# ============ box 风格配色 ============
BOX_BG = "&H0000FFFF"       # 黄底色块
BOX_FG = "&H00000000"       # 黑字
BOX_KW_FG = "&H000000FF"    # 关键词红字（在黄底上放大突出）

# ============ 关键词标记 ============
# 文案里用【】包住要强调的词，例：欢迎来到【智灵泉】
KEYWORD_COLOR = "&H000000FF"   # 默认红；可改（见上方颜色速查）
KEYWORD_BOLD = True


def get_scene(name):
    """取场景配置，名字不存在就回退默认。"""
    return SCENES.get(name) or SCENES[DEFAULT_SCENE]


def get_safe(vertical):
    """按画面方向取安全区比例。"""
    return SAFE_VERTICAL if vertical else SAFE_HORIZONTAL
