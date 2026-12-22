"""Wax-seal (火漆印章) catalogue + usage hints for the Scarlet Gambit overlay."""
from __future__ import annotations

from collections import Counter


# name -> (buy score, short effect)
SEAL_INFO = {
    "取悦": (10, "1张牌计分时：可信度×1.5"),
    "献礼": (10, "1张牌计分时：可信度×2；25%被摧毁"),
    "威慑": (9, "1张牌：+50传闻"),
    "矫饰": (9, "1张牌：+10可信度"),
    "升格": (8, "2张牌各+30传闻"),
    "赋权": (8, "2张牌各+4可信度"),
    "熄迹": (8, "1张牌留在手牌中时：可信度×1.5"),
    "嬗变": (7, "1张牌+50传闻，变无点数无花色"),
    "裂变": (6, "复制1张牌"),
    "枷锁": (6, "1张牌留到回合结束：+3秘密线索"),
    "溢流": (6, "余额翻倍，最多额外+20"),
    "炼金": (5, "1张牌可视为任意花色"),
    "趋光": (5, "最多3张牌转为月牙"),
    "振翅": (5, "最多3张牌转为羽毛"),
    "生息": (5, "最多3张牌转为蔷薇"),
    "结晶": (5, "最多3张牌转为雪花"),
    "机遇": (4, "1张牌：20%+20可信度 / 7%+20线索"),
    "衰变": (3, "摧毁最多2张牌"),
}
SEAL_NAMES = list(SEAL_INFO)
SUIT_SEAL = {"趋光": "M", "振翅": "F", "生息": "R", "结晶": "S"}
SUIT_NAME = {"M": "月牙", "R": "蔷薇", "S": "雪花", "F": "羽毛"}


def shop_verdict(name, raw_state):
    score, effect = SEAL_INFO[name]
    owned = raw_state.get("seals") or []
    if len(owned) >= 2:
        return "不推荐", "印章格已满（2/2）"
    if score >= 9:
        return "推荐买", effect
    if score >= 6:
        return "可买", effect
    return "不推荐", effect


def _rank_val(card):
    r = card[0]
    return 11 if r == "A" else (10 if r in "TJQK" else int(r))


def use_advice(seals, cards, rec, raw_state):
    """Return short usage lines for the currently owned seals."""
    if not seals:
        return []
    if rec.get("action") == "discard":
        return ["先按建议弃牌；补到新牌后再用印章，别急着现在贴。"]
    data = rec.get("data") or {}
    scored = list(data.get("计分牌") or [])
    # distinct by code, high rank first
    scored = sorted(set(scored), key=_rank_val, reverse=True)
    pos = set(rec.get("positions") or [])
    unused = [c for i, c in enumerate(cards, 1) if i not in pos]
    low_unused = min(unused, key=_rank_val) if unused else None
    from advisor_engine import card_cn
    names = lambda cs: "、".join(card_cn(c) for c in cs)
    cn = lambda c: card_cn(c) if c else "?"
    out = []
    for s in seals:
        if s == "取悦":
            t = scored[0] if scored else (cards[0] if cards else "?")
            out.append(f"取悦 → 给 {cn(t)}（计分牌）→ 本次计分可信度×1.5")
        elif s == "献礼":
            t = scored[0] if scored else "?"
            out.append(f"献礼 → 给 {cn(t)} → 可信度×2（25%会碎）")
        elif s == "威慑":
            out.append(f"威慑 → 给 {cn(scored[0] if scored else '?')} → +50传闻")
        elif s == "矫饰":
            out.append(f"矫饰 → 给 {cn(scored[0] if scored else '?')} → +10可信度")
        elif s == "升格":
            ts = scored[:2] or cards[:2]
            out.append(f"升格 → 给 {names(ts)} → 各+30传闻")
        elif s == "赋权":
            ts = scored[:2] or cards[:2]
            out.append(f"赋权 → 给 {names(ts)} → 各+4可信度")
        elif s == "熄迹":
            out.append(f"熄迹 → 贴给 {cn(low_unused)} 并留在手里别出 → 可信度×1.5")
        elif s == "嬗变":
            t = low_unused or (cards[-1] if cards else "?")
            out.append(f"嬗变 → 给 {cn(t)} → +50传闻（无点数花色）")
        elif s == "裂变":
            t = (scored or cards)[0] if cards else "?"
            out.append(f"裂变 → 复制 {cn(t)}（关键成对/高点数牌）")
        elif s == "枷锁":
            out.append(f"枷锁 → 贴给 {cn(low_unused)} 留到回合结束 → +3线索")
        elif s == "机遇":
            out.append(f"机遇 → 给 {cn(scored[0] if scored else '?')}（20%+20可信度 / 7%+20线索）")
        elif s == "衰变":
            out.append("衰变 → 摧毁手里最没用的牌")
        elif s == "炼金":
            out.append("炼金 → 给一张杂色牌当任意花色（凑同花用）")
        elif s in SUIT_SEAL:
            want = SUIT_SEAL[s]
            cnt = Counter(c[1] for c in cards)
            top = cnt.most_common(1)[0] if cnt else (want, 0)
            if top[0] == want:
                out.append(f"{s} → 把最多3张非{SUIT_NAME[want]}牌转成{SUIT_NAME[want]}（当前已有{top[1]}张）")
            else:
                out.append(f"{s} → 最多3张牌转{SUIT_NAME[want]}（当前{SUIT_NAME[want]}{cnt.get(want,0)}张）")
        elif s == "溢流":
            out.append("溢流 → 购买后结算时生效，不用选牌")
        else:
            out.append(f"{s} → {SEAL_INFO.get(s, (0, ''))[1]}")
    return out
