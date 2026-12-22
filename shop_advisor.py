"""Shop-screen text analysis for the Scarlet Gambit overlay.

This stays deliberately lightweight: it recognises known item names in the
OCR text, scores them against the current build, and turns that into a
concrete “buy / skip” list.
"""
from __future__ import annotations

from market import WEIGHTS, LAGER
import seal_advisor


EFFECT_SHORT = {
    "双料拉格": "双发升级：+20传闻/+2可信度",
    "三花拉格": "三方升级：+20传闻/+2可信度",
    "琥珀拉格": "成对升级：+15传闻/+2可信度",
    "同心拉格": "同族升级：+15传闻/+3可信度",
    "五月拉格": "连环升级：+30传闻/+3可信度",
    "烟熏拉格": "三二互证升级：+25传闻/+3可信度",
    "四彩拉格": "四家族升级：+40传闻/+4可信度",
    "完美拉格": "族中秘闻升级：+40传闻/+5可信度",
    "孤独拉格": "散证升级：+10传闻/+2可信度",
    "镜中之冠": "双发时 +10 可信度",
    "默契之冠": "双发时 +60 传闻",
    "双子之冠": "包含成对时 +8 可信度",
    "双射之冠": "包含成对时 +8 可信度",
    "孪生之冠": "包含成对时 +50 传闻",
    "同谋": "每有1名知情者 +3 可信度",
    "节俭": "按剩余弃牌次数加传闻",
    "辐射": "所有打出的牌都参与计分",
    "血蔷薇之冠": "每张计分的蔷薇牌 +3 可信度",
    "血亲之冠": "同族时 +60 传闻",
    "偶合之冠": "偶数点数的计分牌每张 +4 可信度",
    "金月之冠": "每张计分的月牙牌 +3 可信度",
    "霜雪之冠": "每张计分的雪花牌 +3 可信度",
    "长风之冠": "每张计分的羽毛牌 +3 可信度",
    "加冕": "K/Q 计分时可信度 ×2",
    "上流阶层": "J/Q/K 计分时 +30 传闻",
    "首秀": "J/Q/K 计分时 +6 可信度",
    "穷途之冠": "剩余弃牌≥2时 +15 可信度",
    "最后一战": "最后一次出牌时可信度 ×3",
    "辐射": "所有打出的牌都参与计分",
    "同盟": "月牙与蔷薇视作同一花色",
    "苦修": "回合结束剩余弃牌≥3可成长",
}

# For a 双发 (two-pair) build these are the natural pair/two-pair pieces.
PAIR_BOOST = {
    "镜中之冠": 8, "默契之冠": 8, "双射之冠": 6, "双子之冠": 6,
    "孪生之冠": 6, "同谋": 4, "节俭": 4, "辐射": 5, "血蔷薇之冠": 4,
}
FLUSH_ONLY = {"同盟", "亲与爱", "顺与从", "承继之冠", "血亲之冠", "同乐之冠", "亲与爱", "饱和集"}

# Items that exist in the shop but are not in the upstream "recommend"
# weight table. They are still listed so the overlay doesn't silently ignore
# half of the shop; they simply have no automatic buy verdict.
EXTRA_NAMES = ["高等教育", "平民史观", "潜能"]


def _has(text: str, name: str) -> bool:
    if name in text:
        return True
    return name.replace("蔷之冠", "蔷薇之冠").replace("霜雪", "雪花").replace("长风", "羽毛") in text


def analyze_shop(lines, raw_state):
    """Return a dict with headline, detail, offers and verdicts.

    lines is the OCR line list from spvision. Only names from the known
    catalogue are reported; unknown text stays in the raw OCR fallback.
    """
    from spvision import normtext
    alltext = "|".join(normtext(l.get("t", "")) for l in lines)
    build = str(raw_state.get("build") or "双发")
    owned = []
    for k in raw_state.get("knowers") or []:
        if isinstance(k, dict):
            owned.append(str(k.get("name", "")))
        else:
            owned.append(str(k))
    slots = int(raw_state.get("slots") or 5)

    names = []
    for n in list(LAGER) + list(WEIGHTS):
        if n not in names and _has(alltext, n):
            names.append(n)

    offers = []
    for n in names:
        item = {"name": n, "kind": "拉格" if n in LAGER else "知情者"}
        if n in LAGER:
            hand, c, m = LAGER[n]
            item["hand"] = hand
            item["values"] = (c, m)
            item["owned"] = False
            if hand == build:
                item["verdict"] = "优先买"
                item["weight"] = 100
                item["why"] = EFFECT_SHORT.get(n, f"{hand}升级")
            else:
                item["verdict"] = "不推荐"
                item["weight"] = 0
                item["why"] = f"升级的是{hand}，不是主牌型{build}"
        else:
            w = WEIGHTS.get(n, 0)
            item["owned"] = n in owned or (n == "血蔷之冠" and "血蔷薇之冠" in owned)
            if build == "双发":
                w += PAIR_BOOST.get(n, 0)
                if n in FLUSH_ONLY:
                    w -= 5
            elif build in ("同族", "族中秘闻"):
                if n in FLUSH_ONLY:
                    w += 5
            w = max(0, w)
            item["weight"] = w
            if item["owned"]:
                item["verdict"] = "已有"
                item["why"] = "已持有/不重复占格"
            elif w >= 14:
                item["verdict"] = "推荐买"
                item["why"] = EFFECT_SHORT.get(n, f"综合权重 {w}")
            elif w >= 9:
                item["verdict"] = "可买"
                item["why"] = EFFECT_SHORT.get(n, f"综合权重 {w}")
            else:
                item["verdict"] = "不推荐"
                item["why"] = EFFECT_SHORT.get(n, f"综合权重 {w}")
            if not item["owned"] and len(owned) >= slots:
                item["verdict"] = "不推荐"
                item["why"] = f"知情者格已满（{len(owned)}/{slots}）"
        offers.append(item)

    for n in seal_advisor.SEAL_NAMES:
        if not _has(alltext, n):
            continue
        v, why = seal_advisor.shop_verdict(n, raw_state)
        offers.append({"name": n, "kind": "印章", "verdict": v,
                       "weight": seal_advisor.SEAL_INFO[n][0], "why": why, "owned": False})

    offers.sort(key=lambda x: -x["weight"])
    buy = [o for o in offers if o["verdict"] in ("优先买", "推荐买")]
    maybe = [o for o in offers if o["verdict"] == "可买"]
    skip = [o for o in offers if o["verdict"] in ("不推荐", "已有")]

    positives = buy + maybe
    if positives:
        # "可买" is also a recommendation; keep one unambiguous buy list.
        headline = "建议买：" + "、".join(o["name"] for o in positives)
    elif offers:
        headline = "本轮不建议买"
    else:
        headline = "商店：没认到熟悉的商品名"

    parts = []
    for o in offers:
        parts.append(f"{o['verdict']}｜{o['name']}：{o['why']}")
    detail = "\n".join(parts)
    return {"headline": headline, "detail": detail, "offers": offers,
            "buy": [o["name"] for o in buy], "maybe": [o["name"] for o in maybe],
            "skip": [o["name"] for o in skip], "alltext": alltext,
            "other": [n for n in EXTRA_NAMES if _has(alltext, n) and n not in names]}
