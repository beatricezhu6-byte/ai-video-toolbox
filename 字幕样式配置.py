# -*- coding: utf-8 -*-
"""字幕场景预设配置。
用法：在 文案.txt 第一行写  #场景=场景名
     例：#场景=知识
不写默认用「通用」。

每个场景字段：
  font       : 字体名（ASS 用，见下方可选字体表）
  size       : 基准字号
  min_size   : 单行最小字号（长句自动缩，但不小于此值）
  max_chars  : 超过这个字数开始自动缩小
  hl_color   : 逐字高亮色（ASS 格式 &HAABBGGRR，注意是 BGR 顺序）
  base_color : 未读到的字颜色
  outline    : 描边粗细
  shadow     : 投影
  bold       : 是否粗体 (-1 是 / 0 否)

可选字体（本机已装）：
  微软雅黑      Microsoft YaHei      (现代、通用、清晰)
  微软雅黑粗    Microsoft YaHei      + bold
  黑体          SimHei               (硬朗、标题感)
  楷体          KaiTi                (文艺、人文、情感)
  宋体          SimSun               (正式、书卷气)
  仿宋          FangSong             (公文、稳重)
  等线          DengXian             (简洁、细清)

颜色速查（ASS &HAABBGGRR）：
  亮黄  &H0000FFFF    白  &H00FFFFFF    红  &H000000FF
  青蓝  &H00FFC800    橙  &H0060A0FF    绿  &H0000FF00
  粉    &H00FF80FF    金  &H0055BFFF
"""

# ============ 场景预设 ============
SCENES = {
    # 默认：抖音风，黄字高亮，最百搭
    "通用": dict(font="Microsoft YaHei", size=56, min_size=26, max_chars=20,
               hl_color="&H0000FFFF", base_color="&H00FFFFFF",
               outline=4, shadow=2, bold=-1),

    # 知识/干货：清爽白字+青蓝高亮，克制高级
    "知识": dict(font="Microsoft YaHei", size=54, min_size=26, max_chars=20,
               hl_color="&H00FFC800", base_color="&H00FFFFFF",
               outline=3, shadow=2, bold=-1),

    # 情感/故事：楷体，人文味，暖橙高亮
    "情感": dict(font="KaiTi", size=56, min_size=26, max_chars=20,
               hl_color="&H0060A0FF", base_color="&H00FFFFFF",
               outline=3, shadow=2, bold=0),

    # 正式/商务：黑体粗，稳重，金黄高亮
    "商务": dict(font="SimHei", size=52, min_size=24, max_chars=20,
               hl_color="&H0055BFFF", base_color="&H00FFFFFF",
               outline=4, shadow=2, bold=-1),

    # 文艺/书卷：宋体，克制，粉色点缀
    "文艺": dict(font="SimSun", size=54, min_size=26, max_chars=20,
               hl_color="&H00FF80FF", base_color="&H00FFFFFF",
               outline=3, shadow=1, bold=0),
}

DEFAULT_SCENE = "通用"

# ============ 关键词标记 ============
# 在文案里用【】包住要强调的词，例：欢迎来到【智灵泉】
# 关键词会用下面这个颜色常亮显示（不被逐字高亮覆盖）
KEYWORD_COLOR = "&H000000FF"   # 默认红；可改（见上方颜色速查）
KEYWORD_BOLD = True            # 关键词加粗


def get_scene(name):
    """取场景配置，名字不存在就回退默认。"""
    return SCENES.get(name, SCENES[DEFAULT_SCENE])
