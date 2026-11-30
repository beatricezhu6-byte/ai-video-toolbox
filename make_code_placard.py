# -*- coding: utf-8 -*-
"""合成聚合收款码立牌（透明底 PNG），可叠加到收银台实拍画面上。
带微信/支付宝/抖音/银联四平台标识 + 真实可扫二维码。
用法: python make_code_placard.py [输出.png]
"""
import sys
from pathlib import Path
import qrcode
from PIL import Image, ImageDraw, ImageFont, ImageFilter

HERE = Path(__file__).parent
OUT = Path(sys.argv[1]) if len(sys.argv) > 1 else HERE / "_tmp" / "code_placard.png"

W, H = 900, 1520
FONT_BD = "C:/Windows/Fonts/msyhbd.ttc"
FONT_RG = "C:/Windows/Fonts/msyh.ttc"

def font(size, bold=True):
    return ImageFont.truetype(FONT_BD if bold else FONT_RG, size)

def rounded(draw, box, r, fill, outline=None, width=1):
    draw.rounded_rectangle(box, radius=r, fill=fill, outline=outline, width=width)

def main():
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)

    # 立牌主体（白色圆角板 + 灰边 + 轻微阴影）
    m = 40
    shadow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    sd = ImageDraw.Draw(shadow)
    rounded(sd, [m + 14, m + 20, W - m + 14, H - m + 20], 55, (0, 0, 0, 90))
    shadow = shadow.filter(ImageFilter.GaussianBlur(18))
    img.alpha_composite(shadow)
    d = ImageDraw.Draw(img)
    rounded(d, [m, m, W - m, H - m], 55, (255, 255, 255, 255),
            outline=(210, 210, 215, 255), width=5)

    # 顶部标题条（红色渐变感：用整块红）
    rounded(d, [m + 30, m + 34, W - m - 30, m + 190], 28, (230, 45, 45, 255))
    title = "聚合收款码"
    tf = font(78)
    tb = d.textbbox((0, 0), title, font=tf)
    d.text(((W - (tb[2] - tb[0])) / 2, m + 48), title, font=tf, fill=(255, 255, 255, 255))
    sub = "一码通行 · 全平台收款"
    sf = font(34, bold=False)
    sb = d.textbbox((0, 0), sub, font=sf)
    d.text(((W - (sb[2] - sb[0])) / 2, m + 132), sub, font=sf, fill=(255, 230, 230, 255))

    # 四大平台标识（色块圆角 + 白字）
    plats = [
        ("微信支付", (7, 193, 96, 255)),
        ("支付宝", (15, 112, 245, 255)),
        ("抖音支付", (25, 25, 30, 255)),
        ("银联", (210, 40, 50, 255)),
    ]
    y0 = m + 230
    bh, gap = 96, 18
    pf = font(44)
    for i, (name, color) in enumerate(plats):
        x0 = m + 60
        y = y0 + i * (bh + gap)
        rounded(d, [x0, y, W - m - 60, y + bh], 22, color)
        bb = d.textbbox((0, 0), name, font=pf)
        d.text((x0 + 36, y + (bh - (bb[3] - bb[1])) / 2 - 6), name, font=pf,
               fill=(255, 255, 255, 255))
        # 对勾（用线段画，避免字体缺字显示成方框）
        cx, cy = W - m - 105, y + bh / 2
        d.line([(cx - 12, cy), (cx - 2, cy + 12), (cx + 20, cy - 16)],
               fill=(255, 255, 255, 255), width=8, joint="curve")

    # 中间二维码（真实可扫）
    qr = qrcode.QRCode(version=None, error_correction=qrcode.constants.ERROR_CORRECT_M,
                       box_size=12, border=2)
    qr.add_data("https://www.douyin.com/")   # 扫码内容：抖音（可改）
    qr.make(fit=True)
    qr_img = qr.make_image(fill_color="black", back_color="white").convert("RGBA")
    qsz = 620
    qr_img = qr_img.resize((qsz, qsz), Image.NEAREST)
    qx = (W - qsz) // 2
    qy = y0 + 4 * (bh + gap) + 20
    # 白底 + 二维码
    rounded(d, [qx - 24, qy - 24, qx + qsz + 24, qy + qsz + 24], 20,
            (255, 255, 255, 255), outline=(230, 230, 230, 255), width=3)
    img.alpha_composite(qr_img, (qx, qy))
    d = ImageDraw.Draw(img)

    # 底部提示（放在二维码白框下方，确保不被盖住、不出界）
    tip = "扫一扫  立即付款"
    tff = font(42)
    tbb = d.textbbox((0, 0), tip, font=tff)
    tip_y = qy + qsz + 60
    d.text(((W - (tbb[2] - tbb[0])) / 2, tip_y), tip, font=tff,
           fill=(80, 80, 90, 255))

    OUT.parent.mkdir(parents=True, exist_ok=True)
    img.save(OUT)
    print("[OK]", OUT, img.size)

if __name__ == "__main__":
    main()
