"""Advisor bridge for the Scarlet Gambit overlay.

The hand solver and scoring engine come from the MIT-licensed
Gloaming02/silverpalace-auto project (score.py / advise.py / strategy.py),
with a small state-normalisation layer so a player can describe their
current run in state.json using the game's own Chinese names.
"""
from __future__ import annotations

import copy
import json
import os
from itertools import permutations

HERE = os.path.dirname(os.path.abspath(__file__))

import score as _score
import advise as _advise
import strategy as _strategy
import build_advisor as _builds


RANKS = _score.RANKS
SUIT_CN = {"M": "月牙", "R": "蔷薇", "S": "雪花", "F": "羽毛"}
SUIT_SHORT = {"M": "月", "R": "蔷", "S": "雪", "F": "羽"}

# 游戏内显示“血蔷薇之冠”，上游脚本沿用旧简写“血蔷之冠”。
ALIASES = {
    "血蔷薇之冠": "血蔷之冠",
    "雪花之冠": "霜雪之冠",
    "羽毛之冠": "长风之冠",
    "玫瑰之冠": "血蔷之冠",
    "月牙之冠": "金月之冠",
}

# 每升 1 级，牌型基础传闻/可信度增加多少（来自游戏内牌型说明）。
LEVEL_INC = {
    "族中秘闻": (40, 5),
    "四家族": (40, 4),
    "三二互证": (25, 3),
    "同族": (15, 3),
    "连环": (30, 3),
    "三方": (20, 2),
    "双发": (20, 2),
    "成对": (15, 2),
    "散证": (10, 2),
}

KNOWN_IDS = {"辐射": "radiate", "同盟": "alliance", "苦修": "kuxiu", "穷途之冠": "qiongtu"}

DEFAULT_STATE = {
    "build": "staged",
    "levels": {},
    "knowers": [],
    "joy_cards": [],
    "seals": [],
    "discards": 4,
    "plays": 4,
    "slots": 5,
}


def _read_json(path: str):
    with open(path, "r", encoding="utf-8-sig") as f:
        return json.load(f)


def load_raw_state(path: str | None = None) -> dict:
    path = path or os.path.join(HERE, "state.json")
    raw = copy.deepcopy(DEFAULT_STATE)
    if os.path.exists(path):
        try:
            got = _read_json(path)
            if isinstance(got, dict):
                raw.update(got)
        except Exception:
            pass
    return raw


def save_raw_state(raw: dict, path: str | None = None) -> None:
    path = path or os.path.join(HERE, "state.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(raw, f, ensure_ascii=False, indent=2)


def expand_levels(levels_in: dict) -> dict:
    """Accept either {"双发": 2} or upstream {"双发": [60, 4]}."""
    out = {}
    for name, value in (levels_in or {}).items():
        name = ALIASES.get(name, name)
        if name not in _score.BASE:
            continue
        if isinstance(value, (list, tuple)) and len(value) == 2:
            out[name] = (value[0], value[1])
        try:
            lv = int(value)
        except Exception:
            continue
        if lv < 1:
            continue
        b = _score.BASE[name]
        inc = LEVEL_INC[name]
        out[name] = (b[0] + inc[0] * (lv - 1), b[1] + inc[1] * (lv - 1))
    return out


def normalize_state(raw: dict) -> tuple[dict, set]:
    """Turn the human-edited state.json into the shape advise.evaluate wants."""
    knowers = []
    for item in raw.get("knowers") or []:
        if isinstance(item, str):
            item = {"name": item}
        if not isinstance(item, dict):
            continue
        k = dict(item)
        k["name"] = ALIASES.get(k.get("name", ""), k.get("name", ""))
        k.setdefault("id", KNOWN_IDS.get(k["name"], "named"))
        knowers.append(k)
    st = {
        "levels": expand_levels(raw.get("levels") or {}),
        "knowers": knowers,
        "offline_eval": True,
        "slots": int(raw.get("slots", 5) or 5),
    }
    joy = set()
    for c in raw.get("joy_cards") or []:
        c = str(c).upper().replace("10", "T")
        joy.add(c)
    return st, joy


def card_cn(card: str) -> str:
    card = card.upper().replace("10", "T")
    r, s = card[0], card[1]
    return ("10" if r == "T" else r) + (SUIT_CN.get(s) or s)


def cards_cn(cards) -> str:
    return " ".join(card_cn(c) for c in cards)


def card_short(card: str) -> str:
    card = card.upper().replace("10", "T")
    return ("10" if card[0] == "T" else card[0]) + (SUIT_SHORT.get(card[1]) or card[1])


def positions_cn(cards, positions) -> str:
    return "、".join(f"第{i}张 {card_cn(cards[i - 1])}" for i in positions)


def positions_short(cards, positions) -> str:
    return "  ".join(f"{i}·{card_short(cards[i - 1])}" for i in positions)


def analyze_round(cards, target, current, plays, discards, raw_state=None):
    """Return a plain-dict recommendation for one round screen."""
    raw_state = raw_state or load_raw_state()
    st, joy = normalize_state(raw_state)
    build = _builds.resolve_build(raw_state, cards)
    plays = max(1, int(plays))
    discards = max(0, int(discards))
    st["plays"] = plays
    st["disc"] = discards
    st["max_plays"] = int(raw_state.get("plays", 4) or 4)
    st["max_disc"] = int(raw_state.get("discards", 4) or 4)
    st.setdefault("seen", [])

    need = max(0, int(target) - int(current))
    try:
        choices = _advise.solve(cards, st, joy=joy, discards=discards)
        best = choices[0]
    except Exception:
        st["knowers"] = []
        st["levels"] = {}
        choices = _advise.solve(cards, st, joy=set(), discards=discards)
        best = choices[0]

    kind, pos, data = "play", list(best["位置"]), best
    build_move = None
    try:
        build_move = _builds.choose_action(cards, st, choices, build, need)
    except Exception:
        build_move = None
    if build_move:
        kind, pos, data = build_move
    else:
        try:
            move = _strategy.plan(cards, st, need) if need > 0 else None
            if move:
                kind, pos, data = move
        except Exception:
            pass

        if not target:
            kind, pos, data = "play", list(best["位置"]), best

    # Always keep the raw best-play option visible, and (when useful) also
    # show a concrete discard plan, so the UI can say both "弃哪张" and
    # "打哪张" instead of hiding one behind the other.
    can_finish = bool(need and data.get("分数", 0) >= need)
    discard_positions = list(pos) if kind == "discard" else []
    if build_move is None and need > 0 and not can_finish and discards > 0 and not discard_positions:
        try:
            goal = need if plays == 1 else need / plays
            drop = _strategy.draw(cards, st, goal, best["分数"])
            if drop:
                discard_positions = list(drop)
        except Exception:
            pass

    return {
        "action": kind,
        "positions": list(pos),
        "text": ("出牌：\n" + positions_short(cards, pos)) if kind == "play"
                else ("弃牌：\n" + positions_short(cards, pos)),
        "data": data,
        "best": best,
        "choices": choices[:5],
        "need": need,
        "can_finish": can_finish,
        "cards": list(cards),
        "build": build,
        "build_info": _builds.BUILD_INFO.get(build, ""),
        "best_play_positions": list(best["位置"]) if kind == "discard" else list(data["位置"]),
        "best_play": best if kind == "discard" else data,
        "discard_positions": discard_positions,
    }


def pretty_result(rec: dict) -> tuple[str, str]:
    """Return (main message, detail message) for the overlay."""
    if not rec:
        return "", ""
    d = rec["data"]
    name = d.get("牌型", "")
    chips = d.get("传闻", "?")
    mult = d.get("可信度", "?")
    val = d.get("分数", "?")
    if rec["action"] == "discard":
        msg = rec["text"]
        det = f"当前最高：{name} {chips}×{mult}={val}"
    else:
        msg = rec["text"]
        det = f"{name}：{chips}×{mult}＝{val}"
        if rec.get("need"):
            if rec["can_finish"]:
                det += f"  ✅ 过 {rec['need']}"
            else:
                det += f"  （还需 {rec['need']}）"
    return msg, det


_order_cache = {}


def order_advice(cards, target, current, plays, discards, raw_state=None):
    """Try every top-to-bottom ordering of the owned informants for this hand.

    Returns {"names": [...], "changed": bool, "gain": number, ...} or None.
    The returned order is from top to bottom (same direction as the game's
    left-hand informant list / state.json).
    """
    raw_state = raw_state or load_raw_state()
    st, joy = normalize_state(raw_state)
    build = _builds.resolve_build(raw_state, cards)
    ks = st["knowers"]
    if len(ks) < 2 or len(ks) > 8:
        return None
    key = (tuple(cards), target, current, plays, discards, build,
           json.dumps([{k: v for k, v in x.items() if k not in ("id",)} for x in ks],
                      ensure_ascii=False, sort_keys=True),
           json.dumps(st.get("levels") or {}, ensure_ascii=False, sort_keys=True),
           tuple(sorted(joy)))
    if key in _order_cache:
        return _order_cache[key]
    st["plays"] = max(1, int(plays))
    st["disc"] = max(0, int(discards))
    try:
        choices = _advise.solve(cards, st, joy=joy, discards=discards)
    except Exception:
        return None
    if not choices:
        return None
    accepted = _builds.TARGET_TYPES.get(build, {build})
    ranked = [c for c in choices if c["牌型"] in accepted] or choices
    # The top candidates are enough to see which order scores best; for small
    # rosters (<=5) use a wider slice.
    limit = 30 if len(ks) <= 6 else 12
    cand = []
    seen = set()
    for c in ranked:
        k = tuple(c["位置"])
        if k not in seen:
            seen.add(k)
            cand.append(c)
            if len(cand) >= limit:
                break
    cur = tuple(range(len(ks)))
    base = ranked[0]["分数"]
    best = (base, cur)
    for perm in permutations(range(len(ks))):
        if perm == cur:
            continue
        st2 = dict(st)
        st2["knowers"] = [ks[i] for i in perm]
        score = 0
        for c in cand:
            v = _advise.evaluate(c["出牌"], st2, joy, discards)["分数"]
            if v > score:
                score = v
        if score > best[0]:
            best = (score, perm)
    names = [ks[i].get("name", "") for i in best[1]]
    out = {"names": names, "changed": list(best[1]) != list(cur),
           "gain": best[0] - base, "score": best[0]}
    _order_cache[key] = out
    return out


if __name__ == "__main__":
    demo = analyze_round("AM QR JS JF 8R 8S 3S 2M".split(), 150, 0, 4, 4, DEFAULT_STATE)
    print(pretty_result(demo), demo["data"])
