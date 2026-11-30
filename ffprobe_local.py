"""轻量 ffprobe 替身：用 PyAV 读取媒体信息，输出与 ffprobe -print_format json 兼容的 JSON。
用法: python ffprobe_local.py <视频文件>
"""
import sys
import json
import av


def frac_str(value):
    """把 Fraction 转成 'num/den' 字符串。"""
    if value is None:
        return "0/1"
    try:
        return f"{value.numerator}/{value.denominator}"
    except AttributeError:
        return "0/1"


def main(path):
    container = av.open(path)
    streams = []
    for s in container.streams:
        cc = s.codec_context
        if cc is None:
            continue
        st = {
            "index": s.index,
            "codec_name": cc.name,
            "codec_type": s.type,
        }
        if s.duration is not None:
            st["duration"] = str(float(s.duration * s.time_base))
        if getattr(cc, "bit_rate", 0):
            st["bit_rate"] = str(cc.bit_rate)
        if s.type == "video":
            st.update({
                "width": s.width,
                "height": s.height,
                "pix_fmt": cc.pix_fmt or "yuv420p",
                "r_frame_rate": frac_str(s.average_rate),
                "avg_frame_rate": frac_str(s.average_rate),
                "time_base": frac_str(s.time_base),
            })
            sar = getattr(cc, "sample_aspect_ratio", None)
            if sar:
                st["sample_aspect_ratio"] = frac_str(sar)
            # 颜色元数据：只有真有值时才输出，否则 auto-editor 会因非法值报错
            for key, val in (
                ("color_range", getattr(cc, "color_range", None)),
                ("color_space", getattr(cc, "colorspace", None)),
                ("color_primaries", getattr(cc, "color_primaries", None)),
                ("color_transfer", getattr(cc, "color_trc", None)),
            ):
                if val is not None:
                    st[key] = str(val)
        if s.type == "audio":
            st["sample_rate"] = str(cc.sample_rate)
            st["channels"] = cc.channels
            if cc.format:
                st["sample_fmt"] = cc.format.name
        streams.append(st)

    duration = float(container.duration) / 1_000_000 if container.duration else 0
    fmt = {
        "duration": str(duration),
        "bit_rate": str(container.bit_rate) if container.bit_rate else "N/A",
        "tags": {},
    }
    print(json.dumps({"streams": streams, "format": fmt}, ensure_ascii=False))


if __name__ == "__main__":
    main(sys.argv[1])
