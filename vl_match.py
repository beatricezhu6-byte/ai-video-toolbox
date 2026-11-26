# -*- coding: utf-8 -*-
"""语义配画面（确定性规则版，不让 LLM 自由发挥）。

背景：qwen3b 做"文案原句vs画面描述"选择题不可靠——倾向选描述要素最全
的那条，实测扫码配到数钱、批量全塌到同一画面。改成确定性要素匹配：

  1. 画面描述先剔除否定从句（"没有看到二维码"不能算命中二维码）。
  2. 提取每段画面具备的要素（扫码/收银/食物/用餐/街景/点餐...）。
  3. 从文案句提取期望要素（结合 auto_hint 给的大类意图）。
  4. 按要素重合度打分，确定性排序；已用过的素材降权轮换。

全程规则计算，无模型调用，零延迟、可解释、可验证。
"""
import re
from collections import Counter

# 要素 -> 画面描述里的命中词（描述是 VL 生成的中文）
FEATURE_WORDS = {
    "scan":     ["二维码", "扫码", "扫描", "付款码", "收款码", "扫码器", "手机支付", "非接触支付"],
    "checkout": ["收银台", "结账", "数钱", "买单", "自助结账", "收银机", "收银机结账"],
    "food":     ["食物", "用餐", "点餐", "吃", "菜单", "饮料", "食品", "烤", "水果", "包子", "小串"],
    "dine":     ["用餐", "餐厅", "餐饮区", "咖啡店", "快餐店", "点餐"],
    "street":   ["街", "夜市", "市场", "摊位", "购物区", "商业街", "小巷", "商店前"],
}
# 码牌=柜台上立的支付码；VL 描述里常和收银台/二维码同时出现，单独成要素避免泛化到"任何有二维码的画面"
FEATURE_WORDS["sign"] = ["码牌", "立牌", "聚合码", "扫码下单", "促销信息"]
# 支付成功界面 / 小票：合成示意画面补上后，这两类意图才配得出（原来素材库没有）
FEATURE_WORDS["success"] = ["支付成功", "交易成功", "完成", "对勾", "金额", "¥"]
FEATURE_WORDS["receipt"] = ["小票", "收据", "打印", "交易单号", "谢谢惠顾"]
# 文案要素 -> 期望的画面要素集合。权重高的优先满足。
# 结合 auto_hint 大类 + 文案原句关键词。
SENT_FEATURE = [
    # (正则, 期望要素, 权重)
    (r"扫码|扫一单|扫一下|二维码|扫收款码|对着.*码|打开抖音|抖音支付|扫.*付|付好|付款|支付", "scan", 3.0),
    (r"几秒钟|很快就付|秒付|真的快", "scan", 2.0),
    # 支付成功界面：明确说"支付成功/显示成功/金额"时配成功界面
    (r"支付成功|显示成功|成功界面|金额一目了然|清楚写着.*支付", "success", 3.0),
    # 小票：打印小票/收据/交易有据
    (r"小票|收据|打印|交易有据|凭条", "receipt", 3.0),
    # 摆码/装码/聚合码：柜台上立起来的支付码，优先配码牌画面
    (r"摆上.*码|装.*码|聚合码|码牌|立牌|贴上.*码", "sign", 3.0),
    (r"结账|买单|收银台|收银|账单", "checkout", 2.5),
    (r"收款|都能收|收钱|省心", "checkout", 1.5),
    # 真正"吃"的动作优先配用餐场景；单纯"面/招牌"是点菜环节，food 即可
    (r"吃|好吃|端上来|吃得|再来一碗|美食", "dine", 2.5),
    (r"面|菜|餐|招牌|点.*菜", "food", 1.5),
    # 推门/走进是进店动作，配街景店面，不配餐厅内部
    (r"推门|走进|进店|街|巷|逛|新开|记住了|下次还来|环境", "street", 2.0),
]


def _strip_negative(desc):
    """剔除否定从句，避免'没有看到二维码'被当成有二维码。
    按句号/分号切句，含'没有'/'无'且描述要素的整句丢弃。"""
    parts = re.split(r"[。；;]", desc or "")
    keep = []
    for p in parts:
        if re.search(r"没有|无二维码|未看到|看不到|没有显示", p):
            continue
        keep.append(p)
    return "".join(keep)


def features_of_desc(desc):
    """提取画面具备的要素集合。"""
    clean = _strip_negative(desc)
    got = set()
    for feat, words in FEATURE_WORDS.items():
        if any(w in clean for w in words):
            got.add(feat)
    return got


def expected_of_sentence(sentence, hint=""):
    """提取文案句期望的要素 -> 权重。hint 是 auto_hint 的大类词（备用）。"""
    exp = {}
    for pat, feat, w in SENT_FEATURE:
        if re.search(pat, sentence):
            exp[feat] = max(exp.get(feat, 0), w)
    # hint 兜底：把大类意图映射成要素（只在原句没提取到时用）
    if not exp and hint:
        m = {
            "扫码": "scan", "二维码": "scan", "收银": "checkout", "结账": "checkout",
            "餐饮": "food", "早餐": "food", "街景": "street", "人群": "street",
        }
        for k, feat in m.items():
            if k in hint:
                exp[feat] = max(exp.get(feat, 0), 1.0)
    return exp


def score(sentence, desc, hint="", used_count=0):
    """给一句文案和一个画面描述打分。"""
    exp = expected_of_sentence(sentence, hint)
    if not exp:
        return 0.0
    got = features_of_desc(desc)
    s = 0.0
    for feat, w in exp.items():
        if feat in got:
            s += w
        elif feat == "food" and "dine" in got:
            s += w * 0.5  # 餐厅环境算半个食物画面
    # 用过降权：鼓励轮换，但高分画面仍可能复用
    s -= used_count * 0.8
    return s


def match(sentences, index, hints=None, candidate_files=None, used=None):
    """确定性配画面。返回 [(文件名 or None, 分数)]，长度=句子数。"""
    hints = hints or [""] * len(sentences)
    used = dict(used or {})
    items = index.get("items", []) if index else []
    if candidate_files:
        items = [it for it in items if it["file"] in candidate_files] or items
    out = []
    for j, sent in enumerate(sentences):
        best, best_s = None, -1e9
        for it in items:
            sc = score(sent, it.get("desc", ""), hints[j] if j < len(hints) else "",
                       used.get(it["file"], 0))
            if sc > best_s:
                best, best_s = it["file"], sc
        if best_s <= 0:  # 没提取到任何要素，配不出来
            out.append((None, 0.0))
        else:
            out.append((best, round(best_s, 2)))
            used[best] = used.get(best, 0) + 1
    return out
