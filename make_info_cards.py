# -*- coding: utf-8 -*-
"""把用户资料里的真图 + 讲解文字做成竖屏卡片视频片段（纯本地 PIL + ffmpeg）。

画面主体 = 用户自己资料包（PPT）里的真图/官方海报/APP操作截图；
顶部标题带 = 从《抖音支付地推项目_完整解读.pdf》提炼的讲解要点；
底部字幕由工具箱 mix_cut 烧录。内容全部来自用户资料，不编造、不找外部假素材。

输出：vlog/clips/资料讲解卡片/01_xxx.mp4 ... 供工作台 mix 当素材用。
用法: python make_info_cards.py
"""
import os
import subprocess
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).parent
FF = str(ROOT / ".venv" / "Scripts" / "ffmpeg.exe")
SRC = ROOT / "_tmp" / "card_src"
OUTDIR = ROOT / "vlog" / "clips" / "资料讲解卡片"
TMP = ROOT / "_tmp" / "cards"

W, H = 720, 1280
FONT_BD = "C:/Windows/Fonts/msyhbd.ttc"
FONT_RG = "C:/Windows/Fonts/msyh.ttc"

BG = (26, 20, 16)
GOLD = (212, 162, 76)
WHITE = (245, 240, 232)
SHADOW = (0, 0, 0)

# (文件名, 眉标, 标题, 资料图文件名或None, 要点行[(文字,是否重点)])
CARDS = [
    ("00_封面", "资料解读", "抖音支付地推项目", "01_douyin_office.png",
     [("推广收款码给门店 · 每笔流水拿分润", True)]),
    ("01_这是什么生意", "① 这是什么生意", "换码拿分润", None,
     [("推广抖音收款码给门店", False), ("老板换码后，每笔流水你拿分润", True)]),
    ("02_聚合码", "① 这是什么生意", "一码全收", "02_four_advantages.jpg",
     [("微信 · 支付宝 · 抖音 · 银联", True), ("顾客付款习惯不用改", False)]),
    ("03_碰一碰点餐", "① 这是什么生意", "碰一下点餐", "03_scan_poster.jpg",
     [("官方扫码点餐物料，顾客扫码即点", True)]),
    ("04_市场背景", "① 这是什么生意", "支付市场", "04_market_share.jpg",
     [("抖音支付占比 30% 以上", True)]),
    ("05_两条业务线", "业务线", "两条路", None,
     [("① 开收款码（聚合支付进件）", True), ("② 开团购抽佣", True)]),
    ("06_进件实拍", "业务线一 · 进件", "APP 进件操作", "05_jinjian1.jpg",
     [("达圆邦APP → 进件，填商户信息", True), ("上传门头/收银台/经营场所三张实拍", False)]),
    ("07_进件银行", "业务线一 · 进件", "结算信息", "06_jinjian3.jpg",
     [("开户行必须搜索选，不能手输", True), ("每步点「暂存」防丢失", False)]),
    ("08_团购抽佣", "业务线二 · 团购", "抽佣设置", "07_tuangou1.jpg",
     [("全程用业务员自己的手机", False), ("设 2.5 点 = 商家实际总扣 5 点", True)]),
    ("09_团购签约", "业务线二 · 团购", "签约完成", "08_tuangou3.jpg",
     [("上传签字协议 → 验证码签约", True), ("签约成功才算正式开启", False)]),
    ("10_账一收款", "④ 钱怎么分 · 账一", "收款 1 万元", None,
     [("商家到账 9962 元", False), ("平台手续费 0.38% = 38 元", False), ("推广员分润 万5 = 5 元", True)]),
    ("11_账二团购", "④ 钱怎么分 · 账二", "团购 1 万元", None,
     [("商家到账 9500 元", False), ("官方2.5% + 服务商2.5%", False), ("推广员分润 50~100 元", True)]),
    ("12_到账时间", "⑤ 费率与到账", "到账速查", None,
     [("微信/支付宝：D+1 次日到账", True), ("抖音买单/团购：D+5", True), ("D = 顾客付款当天", False)]),
    ("13_四级身份", "⑥ 四级身份", "越往上比例越高", None,
     [("拓店达人（起步）", False), ("资深达人：个人20家+团队100家", False), ("市场合伙人：直属推广500家", True)]),
    ("14_设备奖励", "⑥ 设备", "设备政策", None,
     [("普通码牌 免费", True), ("碰一碰 499 元", False), ("音响 298 押金（流水6万退）", False), ("每台音响奖 150 元", True)]),
    ("15_一句话", "⑦ 你能赚多少", "收入公式", None,
     [("收入 = 名下所有店流水 × 分润比例", True), ("店越多 · 流水越大 · 身份越高", False), ("赚得越多", True)]),
]


def font(size, bold=False):
    return ImageFont.truetype(FONT_BD if bold else FONT_RG, size)


def text_w(draw, text, fnt):
    return draw.textbbox((0, 0), text, font=fnt)[2]


def make_card(item):
    name, eyebrow, title, pic, lines = item
    img = Image.new("RGB", (W, H), BG)

    # 有资料图：放上半部，保持比例、不裁关键内容
    if pic and (SRC / pic).exists():
        src = Image.open(SRC / pic).convert("RGB")
        maxw, maxh = W - 60, 660
        ratio = min(maxw / src.width, maxh / src.height)
        nw, nh = int(src.width * ratio), int(src.height * ratio)
        src = src.resize((nw, nh))
        # 图片居中于 y=120~780
        px, py = (W - nw) // 2, 130 + (660 - nh) // 2
        # 图底柔和阴影
        d0 = ImageDraw.Draw(img)
        d0.rectangle([px - 4, py - 4, px + nw + 4, py + nh + 4], fill=(45, 35, 27))
        img.paste(src, (px, py))
        body_y = 830
    else:
        body_y = 400

    d = ImageDraw.Draw(img)
    d.rectangle([0, 0, 10, H], fill=GOLD)

    # 顶部眉标 + 标题（盖在深色背景，避免压住图）
    d.rectangle([0, 0, W, 116], fill=BG)
    d.text((50, 24), eyebrow, font=font(28), fill=GOLD)
    f_title = font(62, True)
    d.text((50, 58), title, font=f_title, fill=WHITE)

    # 要点带：深色底 + 底部渐变，字幕由工具箱另烧在更下方
    band_top = body_y - 20
    for y in range(band_top, H):
        t = (y - band_top) / max(1, H - band_top)
        c = tuple(int(BG[i] + (12 * t)) for i in range(3))
        d.line([(0, y), (W, y)], fill=c)
    d.line([(50, band_top), (W - 50, band_top)], fill=GOLD, width=2)

    y = body_y + 10
    for text, key in lines:
        f = font(42 if key else 34, key)
        color = GOLD if key else WHITE
        maxw = W - 110
        if text_w(d, text, f) <= maxw:
            d.text((50, y), text, font=f, fill=color)
            y += (58 if key else 48) + 16
        else:
            cur, chunks = "", []
            for ch in text:
                if text_w(d, cur + ch, f) > maxw:
                    chunks.append(cur); cur = ch
                else:
                    cur += ch
            if cur:
                chunks.append(cur)
            for c in chunks:
                d.text((50, y), c, font=f, fill=color)
                y += (58 if key else 48) + 8
            y += 12
        y += 10
    return img


def main():
    OUTDIR.mkdir(parents=True, exist_ok=True)
    TMP.mkdir(parents=True, exist_ok=True)
    for i, item in enumerate(CARDS):
        name = item[0]
        jpg = TMP / f"card_{i:02d}.jpg"
        make_card(item).save(jpg, quality=95)
        out = OUTDIR / (name + ".mp4")
        cmd = [FF, "-y", "-loop", "1", "-i", str(jpg),
               "-vf", f"scale={W}:{H},fade=t=in:st=0:d=0.4",
               "-t", "4.2", "-c:v", "libx264", "-pix_fmt", "yuv420p",
               "-r", "24", "-movflags", "+faststart", str(out), "-loglevel", "error"]
        r = subprocess.run(cmd, capture_output=True, text=True)
        print(("[OK] " if r.returncode == 0 else "[FAIL] ") + name,
              "" if r.returncode == 0 else r.stderr[-200:])


if __name__ == "__main__":
    main()
