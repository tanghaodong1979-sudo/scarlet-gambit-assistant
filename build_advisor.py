"""Multi-build strategy helpers.

The scoring engine (advise.py) already knows every hand type.  This module
adds the missing strategy layer: which build to pursue, which shop items help
that build, and which cards to keep/discard while drawing toward it.

Everything here is heuristic.  It ranks options relative to each other; it is
not a full-game solver and it does not click or play for the user.
"""
from __future__ import annotations

import hashlib
from collections import Counter

import advise
import market
import score
import stage_advisor as _stage


HAND_TYPES = tuple(score.BASE)
AUTO_LABEL = "自动（按局势）"
STAGED_LABEL = _stage.STAGED_LABEL
BUILD_CHOICES = (STAGED_LABEL, AUTO_LABEL) + HAND_TYPES

BUILD_INFO = {
    "族中秘闻": "同花色且连续五张（同花顺）",
    "四家族": "四张同点数",
    "三二互证": "三张同点数 + 一对（葫芦）",
    "同族": "五张同花色（同花）",
    "连环": "五张连续点数（顺子）",
    "三方": "三张同点数",
    "双发": "两组对子",
    "成对": "一组对子",
    "散证": "不成牌型，靠高牌、弃子等效果得分",
}

# Higher hand types that still count as a successful result of the selected
# direction.  The planner always chooses the highest-scoring one available.
TARGET_TYPES = {
    "成对": {"成对", "双发", "三方", "三二互证", "四家族"},
    "双发": {"双发", "三方", "三二互证", "四家族"},
    "三方": {"三方", "三二互证", "四家族"},
    "三二互证": {"三二互证", "四家族"},
    "四家族": {"四家族"},
    "同族": {"同族", "族中秘闻"},
    "连环": {"连环", "族中秘闻"},
    "族中秘闻": {"族中秘闻"},
    "散证": {"散证"},
}

# Automatic mode rotates among the more practical starter directions when a
# run has no investment yet.  The rarer builds remain selectable manually.
STARTER_BUILDS = ("三二互证", "同族", "连环", "三方", "双发")

_ALIASES = {
    "血蔷薇之冠": "血蔷之冠",
    "雪花之冠": "霜雪之冠",
    "羽毛之冠": "长风之冠",
    "月牙之冠": "金月之冠",
    "玫瑰之冠": "血蔷之冠",
}


def canonical_name(name):
    return _ALIASES.get(name, name)


def is_auto(value):
    return str(value or "").strip().lower() in (
        "", "auto", "自动", "自适应", "自动选择", AUTO_LABEL.lower(),
    )


def is_staged(value):
    return _stage.is_staged(value)


def stage_status(raw_state):
    return _stage.stage_status(raw_state)


def staged_hint(raw_state):
    return _stage.hint(raw_state)


def display_option(value):
    if _stage.is_staged(value):
        return _stage.STAGED_LABEL
    return AUTO_LABEL if is_auto(value) or value not in HAND_TYPES else value


def starter_for_session(session_id=None):
    """Stable per-game choice so a new run does not always start with pairs."""
    if not session_id:
        return STARTER_BUILDS[0]
    digest = hashlib.sha256(str(session_id).encode("utf-8")).digest()
    return STARTER_BUILDS[int.from_bytes(digest[:4], "big") % len(STARTER_BUILDS)]


def _level_progress(name, value):
    """How far a level entry has progressed beyond the level-1 baseline."""
    try:
        if isinstance(value, (list, tuple)) and len(value) == 2:
            base = score.BASE[name]
            return max(0.0, ((float(value[0]) / base[0]) + (float(value[1]) / base[1])) / 2 - 1)
        return max(0.0, float(value) - 1)
    except (TypeError, ValueError, ZeroDivisionError):
        return 0.0


def _owned_names(raw_state):
    out = []
    for k in raw_state.get("knowers") or []:
        name = k.get("name", "") if isinstance(k, dict) else str(k)
        out.append(canonical_name(name))
    return out


# These are deliberately *exclusive* specialists: owning one is evidence for
# a direction.  General-purpose knowers (穷途/节俭/加冕 etc.) do not vote.
_AUTO_VOTES = {
    "双发": {"双射之冠": 2, "双子之冠": 2, "孪生之冠": 2, "默契之冠": 3, "镜中之冠": 3},
    "成对": {"二进之冠": 3},
    "同族": {"亲与爱": 3, "血亲之冠": 3, "同乐之冠": 3, "同盟": 2,
             "金月之冠": 1, "血蔷之冠": 1, "霜雪之冠": 1, "长风之冠": 1},
    "连环": {"顺与从": 3, "承继之冠": 3, "流淌之冠": 3, "跳跃": 1},
    "族中秘闻": {"亲与爱": 2, "血亲之冠": 2, "同乐之冠": 2,
                "顺与从": 2, "承继之冠": 2, "流淌之冠": 2, "同盟": 1, "跳跃": 1},
}


def resolve_build(raw_state, cards=None):
    """Return the hand type to pursue for this state.

    Explicit ``build`` values are always respected.  ``auto`` follows actual
    investment (levels first, exclusive knowers second), then a stable
    per-session starter direction.  A known higher-scoring hand is never
    blocked by this value; it only guides direction and discard planning.
    """
    raw = raw_state or {}
    value = raw.get("build")
    if _stage.is_staged(value):
        return _stage.active_build(raw)
    if not is_auto(value) and value in HAND_TYPES:
        return value

    levels = raw.get("levels") or {}
    progress = {h: _level_progress(h, levels[h]) for h in HAND_TYPES if h in levels}
    positive = {h: p for h, p in progress.items() if p > 0}
    if positive:
        best = max(positive, key=lambda h: (positive[h], -HAND_TYPES.index(h)))
        return best

    owned = Counter(_owned_names(raw))
    votes = {h: sum(_AUTO_VOTES.get(h, {}).get(n, 0) * c for n, c in owned.items())
             for h in HAND_TYPES}
    top = max(votes.values(), default=0)
    if top > 0:
        return next(h for h in HAND_TYPES if votes[h] == top)

    saved = raw.get("auto_build")
    if saved in HAND_TYPES:
        return saved
    return starter_for_session(raw.get("game_session"))


def resolve_shop_build(raw_state):
    """Direction whose item weights to use at the shop.

    In staged mode this looks one gear ahead during the preparation window:
    the player still plays 双发, while the shop stocks 同族 pieces for the
    upcoming switch.
    """
    raw = raw_state or {}
    if _stage.is_staged(raw.get("build")):
        return _stage.shop_build(raw)
    return resolve_build(raw)


# ---------------------------------------------------------------------------
# Shop affinity.  market.WEIGHTS is the upstream general/pair-leaning prior;
# each direction switches off effects that cannot trigger and boosts its own.
# ---------------------------------------------------------------------------
BASE_WEIGHTS = dict(market.WEIGHTS)
BASE_WEIGHTS.update({
    "镜中之冠": 10, "弃子之冠": 8, "互斥集": 8,
    "同乐之冠": 8, "承继之冠": 8, "流淌之冠": 7,
})
KNOWER_NAMES = tuple(BASE_WEIGHTS)

_FLUSH_ONLY = frozenset({"同盟", "亲与爱", "血亲之冠", "同乐之冠"})
_STRAIGHT_ONLY = frozenset({"顺与从", "承继之冠", "流淌之冠"})
_FIVE_ONLY = frozenset({"饱和集", "互斥集"})
_PAIR_ANY = frozenset({"双射之冠", "双子之冠", "孪生之冠"})

_DISABLED = {
    "族中秘闻": set(_PAIR_ANY | {"二进之冠", "弃子之冠", "默契之冠", "镜中之冠", "辐射"}),
    "四家族": set(_FLUSH_ONLY | _STRAIGHT_ONLY | _FIVE_ONLY |
                {"二进之冠", "默契之冠", "镜中之冠", "跳跃"}),
    "三二互证": set(_FLUSH_ONLY | _STRAIGHT_ONLY |
                  {"二进之冠", "弃子之冠", "辐射", "跳跃", "互斥集"}),
    "同族": set(_PAIR_ANY | _STRAIGHT_ONLY |
              {"二进之冠", "弃子之冠", "默契之冠", "镜中之冠", "辐射"}),
    "连环": set(_PAIR_ANY | _FLUSH_ONLY |
              {"二进之冠", "弃子之冠", "默契之冠", "镜中之冠", "辐射"}),
    "三方": set(_FLUSH_ONLY | _STRAIGHT_ONLY | _FIVE_ONLY |
              {"二进之冠", "默契之冠", "镜中之冠", "跳跃"}),
    "双发": set(_FLUSH_ONLY | _STRAIGHT_ONLY | _FIVE_ONLY |
              {"二进之冠", "跳跃"}),
    "成对": set(_FLUSH_ONLY | _STRAIGHT_ONLY | _FIVE_ONLY |
              {"默契之冠", "镜中之冠", "跳跃"}),
    "散证": set(_PAIR_ANY | _FLUSH_ONLY | _STRAIGHT_ONLY |
              {"二进之冠", "默契之冠", "镜中之冠"}),
}

_BOOST = {
    "双发": {
        "镜中之冠": 8, "默契之冠": 8, "双射之冠": 6, "双子之冠": 6, "孪生之冠": 6,
        "同谋": 4, "节俭": 4, "辐射": 5, "血蔷之冠": 4, "弃子之冠": 6,
    },
    "成对": {
        "二进之冠": 8, "双射之冠": 6, "双子之冠": 6, "孪生之冠": 6,
        "弃子之冠": 8, "辐射": 4,
    },
    "三方": {"双射之冠": 4, "双子之冠": 4, "孪生之冠": 4, "弃子之冠": 6, "辐射": 3},
    "三二互证": {"双射之冠": 4, "双子之冠": 4, "孪生之冠": 4, "默契之冠": 8,
             "镜中之冠": 8, "饱和集": 6},
    "四家族": {"双射之冠": 4, "双子之冠": 4, "孪生之冠": 4, "加冕": 4, "弃子之冠": 2},
    "同族": {
        "同盟": 12, "亲与爱": 10, "血亲之冠": 10, "同乐之冠": 10, "饱和集": 8,
        "互斥集": 8, "跳跃": 10, "金月之冠": 8, "血蔷之冠": 8, "霜雪之冠": 8, "长风之冠": 8,
    },
    "连环": {
        "顺与从": 10, "承继之冠": 10, "流淌之冠": 10, "饱和集": 8, "互斥集": 8,
        "跳跃": 10, "加冕": 4,
    },
    "族中秘闻": {
        "同盟": 10, "亲与爱": 10, "血亲之冠": 10, "同乐之冠": 8, "顺与从": 10,
        "承继之冠": 10, "流淌之冠": 10, "饱和集": 8, "互斥集": 8, "跳跃": 10,
        "加冕": 4, "金月之冠": 6, "血蔷之冠": 6, "霜雪之冠": 6, "长风之冠": 6,
    },
    "散证": {
        "弃子之冠": 12, "辐射": 10, "跳跃": 8, "互斥集": 4, "饱和集": 4,
        "穷途之冠": 6, "储君之冠": 6, "同谋": 4,
    },
}


def knower_weight(name, build):
    """0-99ish shop priority for a knower under the selected direction."""
    name = canonical_name(name)
    if build not in HAND_TYPES or name in _DISABLED.get(build, ()):
        return 0
    return max(0, int(BASE_WEIGHTS.get(name, 0) + _BOOST.get(build, {}).get(name, 0)))


# ---------------------------------------------------------------------------
# Draw planning.  These helpers only choose cards to keep/discard; the final
# value of a made hand is still computed by advise.evaluate, not here.
# ---------------------------------------------------------------------------
_SUIT_GROUPS_AFTER_ALLIANCE = {"M": "MR", "R": "MR", "S": "SF", "F": "SF"}
_SUIT_CROWN = {"金月之冠": "M", "血蔷之冠": "R", "霜雪之冠": "S", "长风之冠": "F"}
_STRAIGHT_WINDOWS = tuple(score.RANKS[i:i + 5] for i in range(0, len(score.RANKS) - 4))


def _known_names(st):
    return {canonical_name(k.get("name", "")) for k in st.get("knowers", [])}


def _rank_value(card):
    return advise.val(card)


def _keep_extras(cards, keep, max_discard, st):
    if max_discard <= 0:
        return []
    keep = {i for i in keep if 0 <= i < len(cards)}
    drop = [i for i in range(len(cards)) if i not in keep]
    if not drop:
        return []
    if len(drop) > max_discard:
        owned = _known_names(st)
        crowns = {suit: name in owned for name, suit in _SUIT_CROWN.items()}
        def extra_value(i):
            c = cards[i]
            return (_rank_value(c) + (1 if crowns.get(c[1]) else 0), c)
        add_back = sorted(drop, key=extra_value, reverse=True)[:len(drop) - max_discard]
        keep.update(add_back)
        drop = [i for i in range(len(cards)) if i not in keep]
    return [i + 1 for i in sorted(drop)]


def _suit_group(card, owned):
    return _SUIT_GROUPS_AFTER_ALLIANCE[card[1]] if "同盟" in owned else card[1]


def _best_card_for_rank(cards, indices, owned):
    crowns = {suit: name in owned for name, suit in _SUIT_CROWN.items()}
    return max(indices, key=lambda i: (_rank_value(cards[i]), crowns.get(cards[i][1], False), -i))


def _chase_flush(cards, st, max_discard):
    owned = _known_names(st)
    groups = {}
    for i, c in enumerate(cards):
        groups.setdefault(_suit_group(c, owned), []).append(i)
    crowns = {suit: name in owned for name, suit in _SUIT_CROWN.items()}
    def group_value(item):
        _key, idx = item
        return (len(idx), sum(_rank_value(cards[i]) for i in idx),
                max((crowns.get(cards[i][1], False) for i in idx), default=False))
    _key, keep = max(groups.items(), key=group_value)
    return _keep_extras(cards, keep, max_discard, st)


def _chase_straight(cards, st, max_discard):
    owned = _known_names(st)
    crowns = {suit: name in owned for name, suit in _SUIT_CROWN.items()}
    best = None
    for window in _STRAIGHT_WINDOWS:
        wanted = set(window)
        chosen = []
        for i, c in enumerate(cards):
            if c[0] in wanted:
                chosen.append(i)
        # one card per rank
        by_rank = {}
        for i in chosen:
            by_rank.setdefault(cards[i][0], []).append(i)
        picked = [_best_card_for_rank(cards, ids, owned) for ids in by_rank.values()]
        key = (len(picked), sum(_rank_value(cards[i]) for i in picked),
               sum(1 for i in picked if crowns.get(cards[i][1], False)))
        if best is None or key > best[0]:
            best = (key, picked)
    keep = best[1] if best else []
    return _keep_extras(cards, keep, max_discard, st)


def _chase_straight_flush(cards, st, max_discard):
    owned = _known_names(st)
    crowns = {suit: name in owned for name, suit in _SUIT_CROWN.items()}
    groups = {}
    for i, c in enumerate(cards):
        groups.setdefault(_suit_group(c, owned), []).append(i)
    best = None
    for _group, idxs in groups.items():
        by_rank = {}
        for i in idxs:
            by_rank.setdefault(cards[i][0], []).append(i)
        for window in _STRAIGHT_WINDOWS:
            picked = [_best_card_for_rank(cards, by_rank[r], owned)
                      for r in window if r in by_rank]
            key = (len(picked), sum(_rank_value(cards[i]) for i in picked),
                   sum(1 for i in picked if crowns.get(cards[i][1], False)))
            if best is None or key > best[0]:
                best = (key, picked)
    keep = best[1] if best else []
    return _keep_extras(cards, keep, max_discard, st)


def suggest_discard(cards, build, max_discard, st):
    """Positions (1-based) to discard when chasing ``build``.

    Returns [] if the hand already qualifies for the direction (the caller
    should play it instead) or there is nothing sensible to replace.
    """
    if max_discard <= 0 or not cards:
        return []
    counts = Counter(c[0] for c in cards)
    ranks = sorted(counts, key=lambda r: (counts[r], _rank_value(r + "S")), reverse=True)
    keep_limit = len(cards) - min(max_discard, len(cards))
    keep = set()
    if build in ("同族",):
        return _chase_flush(cards, st, max_discard)
    if build == "连环":
        return _chase_straight(cards, st, max_discard)
    if build == "族中秘闻":
        return _chase_straight_flush(cards, st, max_discard)
    if build == "四家族":
        # Every existing pair/trips is a separate chance to draw the missing
        # copies, so keep them all rather than committing to one rank.
        # Start with trips, then add lower pairs only while we can still
        # discard at least one card to chase the fourth copy.
        for r in ranks:
            if counts[r] >= 3:
                idx = {i for i, c in enumerate(cards) if c[0] == r}
                if not keep or len(keep) + len(idx) <= keep_limit:
                    keep.update(idx)
        for r in ranks:
            idx = {i for i, c in enumerate(cards) if c[0] == r}
            if counts[r] >= 2 and not (idx & keep) and len(keep) + len(idx) <= keep_limit:
                keep.update(idx)
        if not keep:
            keep = {i for i, c in enumerate(cards) if c[0] == ranks[0]}
    elif build == "三二互证":
        if len(ranks) >= 2:
            r, q = max(((r, q) for r in counts for q in counts if r != q),
                       key=lambda rx: (min(counts[rx[0]], 3) * 100 + min(counts[rx[1]], 2) * 10,
                                       _rank_value(rx[0] + "S"), _rank_value(rx[1] + "S")))
            keep = {i for i, c in enumerate(cards) if c[0] in (r, q)}
        else:
            keep = set(range(len(cards)))
    elif build == "双发":
        keep = {i for i, c in enumerate(cards) if c[0] in ranks[:2]}
    elif build == "三方":
        for r in ranks:
            if counts[r] >= 2:
                idx = {i for i, c in enumerate(cards) if c[0] == r}
                if len(keep) + len(idx) <= keep_limit:
                    keep.update(idx)
        if not keep:
            keep = {i for i, c in enumerate(cards) if c[0] == ranks[0]}
    elif build == "成对":
        # With no pair at all, keep the highest distinct ranks and redraw the rest.
        keep_count = max(1, len(cards) - max_discard)
        keep = {i for i, c in enumerate(cards)
                if c[0] in set(ranks[:keep_count])}
    else:  # 散证 normally has a direct candidate; fall back to keeping high cards.
        keep = set(range(len(cards)))
    return _keep_extras(cards, keep, max_discard, st)


def choose_action(cards, st, choices, build, need):
    """Build-directed action, or None to fall back to the generic planner.

    - A made hand in the selected family is played (the highest scoring one).
    - If another hand can win *right now*, take the immediate win instead.
    - Otherwise discard toward the selected direction.
    """
    if not choices or build not in TARGET_TYPES:
        return None
    accepted = TARGET_TYPES[build]
    targets = [c for c in choices if c["牌型"] in accepted]
    overall = choices[0]
    if targets:
        target = targets[0]
        if need and target["分数"] < need and overall["分数"] >= need and overall["牌型"] not in accepted:
            return "play", list(overall["位置"]), overall
        return "play", list(target["位置"]), target
    if need and overall["分数"] >= need:
        return None  # a different hand wins now
    if int(st.get("disc", 0)) <= 0:
        return None
    drop = suggest_discard(cards, build, int(st.get("disc", 0)), st)
    if not drop:
        return None
    return "discard", drop, overall
