"""Two-gear plan for a run: 双发 early/mid, 同族 late.

The game is a multi-round climb.  Clearing early rounds is easier with the
consistent, low-variance Two Pair line, while later rounds benefit from the
higher ceiling of Flush (同族).  This module only decides the current gear
from the round progress read from the game screen.

The early gear is kept through mid-game.  During the final part of that gear
the shop starts buying Flush pieces one gear ahead (a preparation window) so
the late switch has something to play.  Playing cards stay on Two Pair until
the switch round; only the shop looks ahead.

Thresholds are fractions of the total rounds, so the same plan works for
8-, 10-, 12- and 14-round rooms.  They are heuristics, not a guarantee.
"""
from __future__ import annotations

import math


STAGED_VALUE = "staged"
STAGED_LABEL = "分阶段：双发→同族"

EARLY_BUILD = "双发"
LATE_BUILD = "同族"

# first 30%: buy 双发 pieces; 30%-60%: still play 双发 but stock 同族 pieces;
# from 60% onward: both play and shop use 同族.
PREP_AT = 0.30
SWITCH_AT = 0.60


def is_staged(value):
    text = str(value or "").strip().lower().replace(" ", "")
    return text in {
        STAGED_VALUE, "分阶段", "分阶段：双发→同族", "分阶段:双发→同族",
        "双发→同族", "双发->同族", "双发转同族", "双发转同花", "阶段切换",
    }


def _round_value(raw, key):
    try:
        return max(0, int((raw or {}).get(key) or 0))
    except (TypeError, ValueError):
        return 0


def stage_status(raw_state):
    """Return the current gear, play direction and shop direction."""
    raw = raw_state or {}
    round_no = _round_value(raw, "round")
    total = _round_value(raw, "round_total")
    known = bool(round_no and total)
    prep_round = switch_round = None
    if known:
        prep_round = max(1, int(math.ceil(PREP_AT * total - 1e-9)))
        switch_round = max(prep_round, int(math.ceil(SWITCH_AT * total - 1e-9)))
    progress = min(1.0, round_no / total) if known else None

    if known and round_no >= switch_round:
        phase, label = "late", "后期"
        play_build = shop_build = LATE_BUILD
    elif known and round_no >= prep_round:
        phase, label = "prepare", "转档准备"
        play_build, shop_build = EARLY_BUILD, LATE_BUILD
    else:
        phase, label = "early", "前中期"
        play_build = shop_build = EARLY_BUILD
    return {
        "known": known,
        "round": round_no,
        "total": total,
        "progress": progress,
        "phase": phase,
        "phase_label": label,
        "play_build": play_build,
        "shop_build": shop_build,
        "prep_round": prep_round,
        "switch_round": switch_round,
    }


def active_build(raw_state):
    """Direction for round play and informant ordering."""
    return stage_status(raw_state)["play_build"]


def shop_build(raw_state):
    """Direction for shop weights (looks ahead during preparation)."""
    return stage_status(raw_state)["shop_build"]


def progress_text(raw_state):
    st = stage_status(raw_state)
    if not st["known"]:
        return "等待读取回合进度"
    return f"第{st['round']}/{st['total']}回合"


def hint(raw_state):
    """Short two-line-friendly status text for the overlay."""
    st = stage_status(raw_state)
    if not st["known"]:
        return "分阶段：前中期双发 → 后期同族（等待读取回合）"
    if st["phase"] == "late":
        return f"分阶段 {st['round']}/{st['total']}｜后期：出牌与商店都用同族"
    if st["phase"] == "prepare":
        return (f"分阶段 {st['round']}/{st['total']}｜仍出牌双发"
                f"｜商店提前备同族｜第{st['switch_round']}回合转同族")
    return (f"分阶段 {st['round']}/{st['total']}｜前中期：双发"
            f"｜第{st['switch_round']}回合转同族")
