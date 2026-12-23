"""红藤秘弈 — a small always-on-top desktop overlay for Silver Palace.

Run:  pythonw overlay.py   (or double-click run_overlay.bat)

It only reads the game window (PrintWindow / screenshot + local Windows OCR).
It never clicks or sends input to the game.
"""
from __future__ import annotations

import copy
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "vendor"))
sys.path.insert(0, HERE)

import tkinter as tk
from tkinter import messagebox

import advisor_engine
import build_advisor as builds
import seal_advisor
import shop_advisor
import spvision

try:
    from market import WEIGHTS, LAGER
except Exception:  # optional convenience only
    WEIGHTS, LAGER = {}, {}


BG = "#151522"
BG2 = "#202035"
FG = "#eae7dd"
MUTED = "#9b98aa"
ACCENT = "#ffd166"
GREEN = "#9ae6a1"


def _font(size, weight="normal"):
    return ("Microsoft YaHei UI", size, weight)


def _has_name(text: str, name: str) -> bool:
    if name in text:
        return True
    variants = {
        "血蔷之冠": ("血蔷薇之冠",),
        "霜雪之冠": ("雪花之冠",),
        "长风之冠": ("羽毛之冠",),
        "金月之冠": ("月牙之冠",),
    }
    return any(v in text for v in variants.get(name, ()))


def shop_message(lines, raw_state):
    """Keyword-based shop summary from OCR text. Returns (headline, detail)."""
    alltext = "|".join(spvision.normtext(l["t"]) for l in lines)
    build = str(raw_state.get("build") or "双发")
    main_lager = None
    for lname, (hand, _c, _m) in LAGER.items():
        if hand == build and _has_name(alltext, lname):
            main_lager = lname
            break

    found_lagers = [n for n in LAGER if _has_name(alltext, n)]
    found_knowers = [(w, n) for n, w in WEIGHTS.items() if _has_name(alltext, n)]
    found_knowers.sort(reverse=True)

    if main_lager:
        headline = f"优先买「{main_lager}」：升级{build}"
    elif found_knowers:
        headline = f"可看：{found_knowers[0][1]}（价值 {found_knowers[0][0]}）"
    elif found_lagers:
        headline = f"看到 {found_lagers[0]}（非当前主牌型）"
    else:
        headline = "商店：未读到熟悉的商品名（看 OCR 文字）"

    bits = []
    if found_lagers:
        bits.append("拉格：" + "、".join(found_lagers))
    if found_knowers:
        bits.append("知情者候选：" + "、".join(n for _w, n in found_knowers[:5]))
    detail = "；".join(bits) if bits else spvision.normtext("|".join(l["t"] for l in lines))[:120]
    return headline, detail


class App:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.auto = tk.BooleanVar(value=True)
        self.busy = False
        self.last_kind = None
        self.settings_win = None
        self.last_shop_snapshot = None
        # per-shop-visit recommendation cache: a shop screen is processed once,
        # so its own recommendation is not applied again on every scan
        self.shop_keys_seen = set()
        self.shop_report_cache = {}
        self.shop_notes_cache = {}
        self._game_session = None

        root.title("红藤秘弈")
        root.configure(bg=BG)
        root.attributes("-topmost", True)
        try:
            root.attributes("-alpha", 0.95)
        except tk.TclError:
            pass
        w, h = 420, 740
        sw = root.winfo_screenwidth()
        x = max(20, sw - w - 40)
        root.geometry(f"{w}x{h}+{x}+60")
        root.minsize(380, 640)

        outer = tk.Frame(root, bg=BG, padx=18, pady=14)
        outer.pack(fill="both", expand=True)

        tk.Label(outer, text="红藤秘弈", fg=ACCENT, bg=BG,
                 font=_font(16, "bold")).pack(anchor="w")

        raw_now = advisor_engine.load_raw_state()
        self.build_var = tk.StringVar(value=builds.display_option(raw_now.get("build")))
        build_row = tk.Frame(outer, bg=BG)
        build_row.pack(fill="x", pady=(4, 1))
        tk.Label(build_row, text="目标流派", fg=MUTED, bg=BG,
                 font=_font(9)).pack(side="left")
        self.build_menu = tk.OptionMenu(build_row, self.build_var, *builds.BUILD_CHOICES,
                                       command=self._on_build_change)
        self.build_menu.configure(bg=BG2, fg=FG, activebackground=BG2, activeforeground=ACCENT,
                                  highlightthickness=0, relief="flat", bd=0, padx=6,
                                  font=_font(9))
        self.build_menu["menu"].configure(bg=BG2, fg=FG, activebackground=ACCENT,
                                          activeforeground="#171717", font=_font(9))
        self.build_menu.pack(side="right")
        self.build_hint_var = tk.StringVar(value="")
        tk.Label(outer, textvariable=self.build_hint_var, fg=GREEN, bg=BG, justify="left",
                 anchor="w", wraplength=380, font=_font(8)).pack(anchor="w")

        self.conn = tk.Label(outer, text="● 正在寻找《白银之城》窗口…", fg=MUTED, bg=BG,
                             font=_font(9))
        self.conn.pack(anchor="w", pady=(5, 8))

        self.info_var = tk.StringVar(value="轮次 —　目标 —　我方 —\n出牌 —　弃牌 —")
        tk.Label(outer, textvariable=self.info_var, fg=FG, bg=BG, justify="left",
                 font=_font(10)).pack(anchor="w")

        tk.Frame(outer, bg=BG2, height=1).pack(fill="x", pady=10)

        tk.Label(outer, text="手牌", fg=MUTED, bg=BG, font=_font(9)).pack(anchor="w")
        self.hand_var = tk.StringVar(value="等待识别发牌界面…")
        tk.Label(outer, textvariable=self.hand_var, fg=FG, bg=BG, justify="left",
                     wraplength=370, font=_font(11, "bold")).pack(anchor="w", pady=(0, 8))

        self.action_var = tk.StringVar(value="")
        tk.Label(outer, textvariable=self.action_var, fg=ACCENT, bg=BG, justify="left",
                 wraplength=370, font=_font(13, "bold")).pack(anchor="w", pady=(4, 2))

        self.detail_var = tk.StringVar(value=" ")
        tk.Label(outer, textvariable=self.detail_var, fg=GREEN, bg=BG, justify="left",
                 wraplength=370, font=_font(10)).pack(anchor="w")

        self.extra_var = tk.StringVar(value="")
        tk.Label(outer, textvariable=self.extra_var, fg=MUTED, bg=BG, justify="left",
                 wraplength=370, font=_font(9)).pack(anchor="w", pady=(4, 0))

        tk.Frame(outer, bg=BG2, height=1).pack(fill="x", pady=(12, 6))

        row = tk.Frame(outer, bg=BG)
        row.pack(fill="x")
        tk.Checkbutton(row, text="自动刷新", variable=self.auto, fg=FG, bg=BG,
                       activebackground=BG, activeforeground=FG, selectcolor=BG2,
                       highlightthickness=0, font=_font(9)).pack(side="left")
        tk.Button(row, text="立即分析 (F8)", command=self.analyze_click, bg=BG2, fg=FG,
                  activebackground=BG2, activeforeground=FG, relief="flat",
                  font=_font(9), padx=6).pack(side="right")

        actions = tk.Frame(outer, bg=BG)
        actions.pack(fill="x", pady=(6, 0))
        tk.Button(actions, text="状态设置", command=self.open_settings, bg=BG2, fg=FG,
                  activebackground=BG2, activeforeground=FG, relief="flat",
                  font=_font(9), padx=8).pack(side="left")
        tk.Button(actions, text="重置本局", command=self.reset_current_run, bg=BG2, fg=FG,
                  activebackground=BG2, activeforeground=FG, relief="flat",
                  font=_font(9), padx=8).pack(side="left", padx=(6, 0))

        self.note_var = tk.StringVar(value="")
        tk.Label(outer, textvariable=self.note_var, fg=MUTED, bg=BG, justify="left",
                 wraplength=380, font=_font(8)).pack(anchor="w", pady=(8, 0))

        tk.Label(outer,
                 text="免责声明：本工具为非官方第三方辅助，仅供个人学习与娱乐使用，与游戏开发商及发行商无关；使用本工具产生的一切后果由使用者自行承担。",
                 fg=MUTED, bg=BG, justify="left", wraplength=380,
                 font=_font(8)).pack(anchor="w", pady=(8, 0))

        root.bind("<F8>", lambda e: self.analyze_click())
        self.ensure_state_file()
        self._refresh_build_hint()
        self.root.after(500, self.tick)

    # ------------------------------------------------------------------ state
    def state_path(self):
        return os.path.join(HERE, "state.json")

    def ensure_state_file(self):
        if not os.path.exists(self.state_path()):
            advisor_engine.save_raw_state(advisor_engine.DEFAULT_STATE, self.state_path())

    @staticmethod
    def _has_old_run_data(raw):
        fields = ("levels", "knowers", "joy_cards", "seals", "discards", "plays", "slots",
                  "round", "round_total")
        return any(raw.get(key) != advisor_engine.DEFAULT_STATE.get(key) for key in fields)

    def _clear_analysis_cache(self):
        self.last_kind = None
        self.last_shop_snapshot = None
        self.shop_keys_seen.clear()
        self.shop_report_cache.clear()
        self.shop_notes_cache.clear()

    def _fresh_run_state(self, old_raw=None, session_id=None):
        """Clear per-run progress while keeping the player's build preference."""
        fresh = copy.deepcopy(advisor_engine.DEFAULT_STATE)
        if old_raw and old_raw.get("build"):
            fresh["build"] = old_raw["build"]
        if session_id:
            fresh["game_session"] = session_id
        if builds.is_auto(fresh.get("build")):
            fresh["auto_build"] = builds.starter_for_session(session_id)
        advisor_engine.save_raw_state(fresh, self.state_path())
        return fresh

    def _sync_game_session(self, hwnd, raw):
        """Reset automatically when the game process has been restarted."""
        session_id = spvision.window_session_id(hwnd)
        if not session_id:
            return False
        self._game_session = session_id
        recorded = raw.get("game_session")
        if recorded == session_id:
            return False
        if not recorded and not self._has_old_run_data(raw):
            # First launch of this version with a clean state: just remember
            # which game process it belongs to. A non-default state without a
            # session marker is from an older version and may be stale.
            raw["game_session"] = session_id
            if builds.is_auto(raw.get("build")) and not raw.get("auto_build"):
                raw["auto_build"] = builds.starter_for_session(session_id)
            advisor_engine.save_raw_state(raw, self.state_path())
            return False
        self._fresh_run_state(raw, session_id)
        self._clear_analysis_cache()
        self._log_auto("检测到游戏重新启动，已自动重置本局状态（保留主牌型）。")
        return True

    def reset_current_run(self):
        """Manual reset for a new run started inside the same game process."""
        if not messagebox.askyesno(
                "重置本局",
                "清空上一局的牌型等级、知情者、joy_cards、火漆印章和回合进度？\n流派设置会保留。",
                parent=self.root):
            return False
        raw = advisor_engine.load_raw_state()
        session_id = self._game_session or raw.get("game_session")
        self._fresh_run_state(raw, session_id)
        self._clear_analysis_cache()
        if self.settings_win is not None and self.settings_win.winfo_exists():
            self.settings_win.destroy()
        self.settings_win = None
        self._log_auto("已手动重置本局状态（保留主牌型）。")
        self.set_text(
            hand="已重置，等待识别下一屏…", action="", detail=" ", extra="",
            note=f"本局已重置：等级、知情者、joy_cards、印章、回合进度已清空；保留流派「{builds.display_option(raw.get('build'))}」。",
        )
        self._refresh_build_hint()
        return True

    def _record_round_progress(self, raw, round_info):
        """Persist the round read from the game so the gear can follow it."""
        if not round_info:
            return raw
        try:
            round_no, total = int(round_info[0]), int(round_info[1])
        except (TypeError, ValueError, IndexError):
            return raw
        if round_no <= 0 or total <= 0:
            return raw
        if raw.get("round") == round_no and raw.get("round_total") == total:
            return raw
        old_stage = builds.stage_status(raw)
        raw["round"], raw["round_total"] = round_no, total
        advisor_engine.save_raw_state(raw, self.state_path())
        new_stage = builds.stage_status(raw)
        if builds.is_staged(raw.get("build")) and old_stage["known"] and old_stage["phase"] != new_stage["phase"]:
            self._log_auto(
                f"分阶段档位切换：{new_stage['phase_label']}（第{round_no}/{total}回合，"
                f"出牌→{new_stage['play_build']}，商店→{new_stage['shop_build']}）。"
            )
        return raw

    def _refresh_build_hint(self, raw=None):
        raw = raw if raw is not None else advisor_engine.load_raw_state()
        if builds.is_staged(raw.get("build")):
            self.build_hint_var.set(builds.staged_hint(raw))
        else:
            resolved = builds.resolve_build(raw)
            prefix = "自动选择 → " if builds.is_auto(raw.get("build")) else "目标："
            self.build_hint_var.set(f"{prefix}{resolved}：{builds.BUILD_INFO.get(resolved, '')}")
        self.build_var.set(builds.display_option(raw.get("build")))

    def _on_build_change(self, label):
        raw = advisor_engine.load_raw_state()
        if label == builds.AUTO_LABEL:
            value = "auto"
        elif label == builds.STAGED_LABEL:
            value = "staged"
        else:
            value = label
        raw["build"] = value
        if value == "auto":
            raw.pop("auto_build", None)
            raw["auto_build"] = builds.resolve_build(raw)
        else:
            raw.pop("auto_build", None)
        advisor_engine.save_raw_state(raw, self.state_path())
        self._clear_analysis_cache()
        self._refresh_build_hint(raw)
        resolved = builds.resolve_build(raw)
        self._log_auto(f"手动切换目标流派为：{builds.display_option(value)}（当前方向 {resolved}）。")
        if builds.is_staged(value):
            self.note_var.set(f"已切换到分阶段：{builds.staged_hint(raw)}。")
        else:
            self.note_var.set(f"已切换：{builds.display_option(value)}　当前方向 {resolved}。下一屏起按新流派给建议。")

    # --------------------------------------------------- auto purchase tracker
    def _log_auto(self, text):
        try:
            with open(os.path.join(HERE, "auto_updates.log"), "a", encoding="utf-8") as f:
                f.write(time.strftime("%Y-%m-%d %H:%M:%S  ") + text + "\n")
        except OSError:
            pass

    def _auto_update_shop(self, prev, cur, raw):
        """Infer a purchase from two consecutive shop snapshots.

        Nothing is changed unless the evidence agrees: the screen's 知情者 count
        must go up by exactly the number of missing offer names (or exactly one
        lager must disappear with no replacement offers).
        """
        notes = []
        if prev == cur:
            return notes
        pn, cn = prev.get("knowers"), cur.get("knowers")
        if pn is None or cn is None:
            return notes
        prev_names = set(prev.get("names") or [])
        cur_names = set(cur.get("names") or [])
        lost = sorted(prev_names - cur_names)
        added = sorted(cur_names - prev_names)
        dk = cn - pn
        changed = False
        pm, cm = prev.get("money"), cur.get("money")
        money_drop = (pm - cm) if (pm is not None and cm is not None) else None

        def clean(n):
            return {"血蔷薇之冠": "血蔷之冠"}.get(n, n)

        def add_knowers(names):
            nonlocal changed
            cur_owned = [clean(k.get("name", "") if isinstance(k, dict) else k)
                         for k in raw.get("knowers", [])]
            really_new = [n for n in names if clean(n) not in cur_owned]
            if really_new:
                for n in really_new:
                    raw.setdefault("knowers", []).append({"name": n})
                notes.append("已自动加入知情者：" + "、".join(really_new))
                changed = True
            return really_new

        def bump_lagers(names):
            nonlocal changed
            for n in names:
                hand = LAGER[n][0]
                old = (raw.get("levels") or {}).get(hand, 1)
                if not isinstance(old, (int, float)):
                    notes.append(f"⚠ 检测到买了「{n}」，但 levels['{hand}'] 不是数字，请手动改。")
                    continue
                raw.setdefault("levels", {})[hand] = int(old) + 1
                notes.append(f"已把「{hand}」升到 {int(old) + 1} 级（{n}）")
                changed = True

        if dk > 0:
            candidates = [n for n in lost if n not in LAGER]
            if len(candidates) == dk:
                add_knowers(candidates)
            else:
                notes.append(f"⚠ 看到知情者 {pn}→{cn}，但没认准是哪张（候选：{'、'.join(candidates) or '未知'}）；state 未改，请到「状态设置」补。")
            lost_lagers = [n for n in lost if n in LAGER]
            if lost_lagers and not added:
                bump_lagers(lost_lagers)
        elif dk == 0:
            lost_lagers = [n for n in lost if n in LAGER]
            # A lager costs 3. If both balances were readable, require the
            # balance to agree before trusting a missing OCR name (a random
            # OCR miss must not bump a level or lose a knower).
            if lost_lagers and not added and (money_drop is None or money_drop == 3):
                bump_lagers(lost_lagers)
            elif cur.get("seals") is not None and prev.get("seals") is not None and cur["seals"] > prev["seals"]:
                notes.append("检测到买了火漆印章（不影响出牌计分，state 无需改）。")
            elif added and lost:
                notes.append("看到商店换了一批商品（刷新/重随），state 未改。")
        else:
            notes.append(f"⚠ 知情者数量减少 {pn}→{cn}（可能卖了卡）；state 未自动改，请到「状态设置」删掉对应知情者。")

        if changed:
            advisor_engine.save_raw_state(raw, self.state_path())
        if notes:
            self._log_auto("；".join(notes))
        return notes

    def _apply_shop_suggestions(self, report, raw):
        """User's rule: buy everything we recommend, so write those into state now.

        Returns human-readable notes for the overlay. The recommendation is
        recorded before the state is re-read; the caller keeps showing the
        pre-purchase verdict on this same shop screen.
        """
        notes = []
        changed = False
        for o in report.get("offers", []):
            if o.get("verdict") not in ("优先买", "推荐买", "可买"):
                continue
            if o.get("owned"):
                continue
            name = o["name"]
            if o.get("kind") == "印章":
                seals = raw.setdefault("seals", [])
                if len(seals) >= 2:
                    notes.append(f"⚠ {name} 已推荐，但 state 里已有2枚印章，未记")
                    continue
                seals.append(name)
                notes.append(f"买印章 {name}")
                changed = True
                continue
            if o.get("kind") == "拉格":
                hand = o.get("hand")
                if not hand:
                    continue
                old = (raw.get("levels") or {}).get(hand, 1)
                if not isinstance(old, (int, float)):
                    notes.append(f"⚠ {name} 已推荐，但 levels['{hand}'] 不是数字，未记")
                    continue
                raw.setdefault("levels", {})[hand] = int(old) + 1
                notes.append(f"买 {name} → {hand}升到{int(old)+1}级")
                changed = True
            else:
                existing = [builds.canonical_name(k.get("name", "") if isinstance(k, dict) else k)
                            for k in raw.get("knowers", [])]
                if builds.canonical_name(name) in existing:
                    continue
                slots = int(raw.get("slots") or 5)
                if len(existing) >= slots:
                    notes.append(f"⚠ {name} 已推荐，但知情者格已满（{len(existing)}/{slots}），未记")
                    continue
                raw.setdefault("knowers", []).append({"name": name})
                notes.append(f"买知情者 {name}")
                changed = True
        if changed:
            advisor_engine.save_raw_state(raw, self.state_path())
        if notes:
            self._log_auto("按建议预记（假设已购买）：" + "；".join(notes))
        return notes

    def open_settings(self):
        if self.settings_win is not None and self.settings_win.winfo_exists():
            self.settings_win.lift()
            return
        win = tk.Toplevel(self.root)
        self.settings_win = win
        win.title("当前局状态 · state.json")
        win.configure(bg=BG)
        win.attributes("-topmost", True)
        win.geometry("690x600")

        tk.Label(win, text="当前牌型等级 / 知情者（顺序＝游戏里从上到下）",
                 fg=ACCENT, bg=BG, font=_font(12, "bold")).pack(anchor="w", padx=14, pady=(10, 2))
        help_text = (
            'levels：{"双发": 2} → 双发 2 级；空的 {} 表示全是 1 级。\n'
            'knowers：按游戏里从上到下写；可选 joy=1.5、blue、red 等。例：\n'
            '  [{"name":"镜中之冠"},{"name":"同谋","joy":1.5}]\n'
            'joy_cards：被“取悦”的牌，如 ["AS"]。'
        )
        tk.Label(win, text=help_text, fg=MUTED, bg=BG, justify="left",
                 font=_font(9)).pack(anchor="w", padx=14)
        txt = tk.Text(win, bg=BG2, fg=FG, insertbackground=FG, relief="flat",
                      font=("Consolas", 11), wrap="none")
        txt.pack(fill="both", expand=True, padx=14, pady=8)
        txt.insert("1.0", json.dumps(advisor_engine.load_raw_state(), ensure_ascii=False, indent=2))

        def save():
            try:
                raw = json.loads(txt.get("1.0", "end"))
                if not isinstance(raw, dict):
                    raise ValueError("顶层必须是 JSON 对象")
                if self._game_session and not raw.get("game_session"):
                    raw["game_session"] = self._game_session
                advisor_engine.save_raw_state(raw)
                self._refresh_build_hint(raw)
                self.note_var.set("已保存 state.json，下次分析即时生效。")
                win.destroy()
            except Exception as e:
                messagebox.showerror("state.json 无法保存", str(e), parent=win)

        btns = tk.Frame(win, bg=BG)
        btns.pack(fill="x", padx=14, pady=(0, 10))
        tk.Button(btns, text="保存并应用", command=save, bg=ACCENT, fg="#171717",
                  relief="flat", font=_font(10, "bold"), padx=10).pack(side="left")
        tk.Button(btns, text="关闭", command=win.destroy, bg=BG2, fg=FG,
                  relief="flat", font=_font(9), padx=8).pack(side="right")

    # ---------------------------------------------------------------- analyze
    def set_text(self, conn=None, info=None, hand=None, action=None, detail=None, extra=None, note=None):
        if conn is not None:
            self.conn.config(text=conn)
        if info is not None:
            self.info_var.set(info)
        if hand is not None:
            self.hand_var.set(hand)
        if action is not None:
            self.action_var.set(action)
        if detail is not None:
            self.detail_var.set(detail)
        if extra is not None:
            self.extra_var.set(extra)
        if note is not None:
            self.note_var.set(note)

    def analyze_click(self):
        if not self.busy:
            self.analyze()

    def tick(self):
        if self.auto.get() and not self.busy:
            self.analyze()
        self.root.after(1500, self.tick)

    def analyze(self):
        self.busy = True
        try:
            if not self.last_kind:
                self.set_text(conn="● 扫描中…")
                self.root.update_idletasks()
            hwnd = spvision.find_game_window()
            if not hwnd:
                self.set_text(conn="● 没有找到《白银之城》窗口",
                              info="轮次 —　目标 —　我方 —\n出牌 —　弃牌 —",
                              hand="请打开游戏并保持窗口化。",
                              action="", detail=" ", extra="",
                              note="只读取游戏窗口，绝不点击或控制鼠标。")
                self.last_kind = None
                return
            self._sync_game_session(hwnd, advisor_engine.load_raw_state())
            self._refresh_build_hint()
            im = spvision.capture_window(hwnd)
            lines = spvision.ocr_from_pil(im)
            kind = spvision.screen_kind(lines)
            if kind in ("round", "round_start", "select"):
                # leaving the shop: the next shop visit starts with fresh advice
                self.last_shop_snapshot = None
                self.shop_keys_seen.clear()
                self.shop_report_cache.clear()
                self.shop_notes_cache.clear()
            raw = advisor_engine.load_raw_state()

            if kind == "round":
                info = spvision.parse_round(lines)
                self._record_round_progress(raw, info.get("round"))
                self._refresh_build_hint(raw)
                hand = spvision.read_hand(im)
                cards = [h["card"] for h in hand]
                target = info["target"] or 0
                current = info["current"] or 0
                plays = info["plays"] if info["plays"] is not None else 4
                discards = info["discards"] if info["discards"] is not None else 4
                rnd = f"{info['round'][0]}/{info['round'][1]}" if info["round"] else "—"
                know = f"{info['knowers'][0]}/{info['knowers'][1]}" if info["knowers"] else "—"
                seal = f"{info['seals'][0]}/{info['seals'][1]}" if info["seals"] else "—"
                info_txt = f"轮次 {rnd}　目标 {target or '—'}　我方 {current}\n出牌 {plays}　弃牌 {discards}\n知情者 {know}　火漆印章 {seal}"
                if not cards:
                    self.set_text(conn="● 已连接 · 出牌界面（未读到完整手牌）",
                                  info=info_txt, hand="（手牌识别失败，可能正在发牌/选牌动画中）",
                                  action="", detail=" ", extra="")
                    self.last_kind = kind
                    return
                if any(not c or c[0] == "?" for c in cards):
                    self.set_text(conn="● 已连接 · 出牌界面（识别不完整）",
                                  info=info_txt, hand=" ".join(cards),
                                  action="", detail="手牌识别有误，稍等重试。")
                    self.last_kind = kind
                    return
                self.set_text(conn="● 已连接 · 出牌界面", info=info_txt,
                              hand=advisor_engine.cards_cn(cards), action="分析中…", detail="")
                self.root.update_idletasks()
                rec = advisor_engine.analyze_round(cards, target, current, plays, discards, raw)
                data = rec["data"]
                detail = f"{data.get('牌型')}：{data.get('传闻')}×{data.get('可信度')}＝{data.get('分数')}"
                if rec.get("need"):
                    detail += (f"  ✅ 过 {rec['need']}" if rec.get("can_finish") else f"  （还需 {rec['need']}）")
                extras = []
                if rec["action"] == "discard":
                    msg = "建议先弃牌：\n" + advisor_engine.positions_short(cards, rec["positions"])
                    detail = (f"追「{rec.get('build', '')}」：{rec.get('build_info', '')}　"
                              "当前最高：" + detail)
                    extras.append("不弃直接出：" + advisor_engine.positions_short(cards, rec.get("best_play_positions", rec["positions"])) +
                                  f"（{data.get('牌型')} {data.get('分数')}）")
                else:
                    msg = "建议出牌：\n" + advisor_engine.positions_short(cards, rec["positions"])
                    if rec.get("discard_positions"):
                        extras.append("也可先弃：" + advisor_engine.positions_short(cards, rec["discard_positions"]) +
                                      "（补牌后重新分析）")
                if not info["target"]:
                    extras.insert(0, "目标分没读到：只按当前最高牌型给建议。")
                own_n = len(raw.get("knowers") or [])
                seals_owned = [s if isinstance(s, str) else s.get("name", "") for s in (raw.get("seals") or [])]
                if seals_owned:
                    for line in seal_advisor.use_advice(seals_owned, cards, rec, raw):
                        extras.append("🔥 " + line)
                elif info["seals"] and info["seals"][0] > 0:
                    extras.append("🔥 画面有火漆印章，但 state 里没登记；请到「状态设置」补上 seals。")
                try:
                    od = advisor_engine.order_advice(cards, target, current, plays, discards, raw)
                    if od:
                        if od["changed"]:
                            extras.append("知情者排序（上→下）：" + " → ".join(od["names"]) +
                                          f"（最高分 +{od['gain']}）")
                        else:
                            extras.append("知情者顺序：当前已最优 → " + " → ".join(od["names"]))
                except Exception:
                    pass
                if info["knowers"] and info["knowers"][0] != own_n:
                    note = (f"⚠ 画面知情者 {info['knowers'][0]}/{info['knowers'][1]}，state.json 只有 {own_n} 条："
                            "点「状态设置」同步，否则分数会不准。")
                else:
                    note = "分数按「状态设置」里的等级与知情者计算；与游戏不符就补充那里。"
                if info["seals"] and info["seals"][0] != len(seals_owned):
                    note += f"\n⚠ 画面火漆印章 {info['seals'][0]}/{info['seals'][1]}，state 记了 {len(seals_owned)} 枚；用掉或买了请在状态设置改 seals。"
                self.set_text(conn="● 已连接 · 出牌界面", hand=advisor_engine.cards_cn(cards),
                              action=msg, detail=detail, extra="\n".join(extras), note=note)
                self.last_kind = kind
                return

            if kind == "shop":
                info = spvision.parse_round(lines)
                if info["knowers"] and int(info["knowers"][1]) != int(raw.get("slots") or 5):
                    raw["slots"] = int(info["knowers"][1])
                    advisor_engine.save_raw_state(raw, self.state_path())
                report = shop_advisor.analyze_shop(lines, raw)
                left = [o["name"] for o in report["offers"]] + list(report.get("other") or [])
                key = (tuple(sorted(set(left))),
                       info["knowers"][0] if info["knowers"] else None,
                       info["seals"][0] if info["seals"] else None)
                auto_notes = []
                if key not in self.shop_keys_seen:
                    # User's rule: buy every recommended item. Record that
                    # recommendation immediately (do not wait for the purchase).
                    self.shop_keys_seen.add(key)
                    self.shop_report_cache[key] = report
                    auto_notes = self._apply_shop_suggestions(report, raw)
                    self.shop_notes_cache[key] = auto_notes
                else:
                    # Same shop screen: keep showing the verdict that was made
                    # before its recommendation was booked.
                    report = self.shop_report_cache.get(key, report)
                    auto_notes = self.shop_notes_cache.get(key, [])
                own_n = len(raw.get("knowers") or [])
                if info["knowers"]:
                    info_txt = f"知情者 画面 {info['knowers'][0]}/{info['knowers'][1]}　·　state 已记 {own_n} 条"
                else:
                    info_txt = "桌边服务（OCR 读到的商品如下）"
                seen_names = [o["name"] for o in report["offers"]] + list(report.get("other") or [])
                extra = ("识别到：" + "、".join(seen_names)) if seen_names else "（未读到熟悉商品名）"
                if report.get("other"):
                    extra += "\n未评级：可按画面描述自行判断。"
                if auto_notes:
                    note = ("已按你的规则把建议自动记入 state（假设你会买）：\n" + "；".join(auto_notes) +
                            "\n还没实际购买时，state 会比画面提前一点。")
                elif info["knowers"] and info["knowers"][0] != own_n:
                    note = f"⚠ 知情者数量不同步：点「状态设置」把本局的知情者/等级补上，再买下一件前先同步。"
                else:
                    note = "本屏没有需要自动记入的建议。换了新商品会自动重新判断并记账。"
                self.set_text(conn="● 已连接 · 桌边服务", info=info_txt,
                              hand="", action=report["headline"], detail=report["detail"] or " ",
                              extra=extra, note=note)
                self.last_kind = kind
                return

            if kind == "round_start":
                whole = "|".join(spvision.normtext(l["t"]) for l in lines)
                round_info = spvision.parse_round(lines)
                self._record_round_progress(raw, round_info.get("round"))
                self._refresh_build_hint(raw)
                target = round_info.get("target")
                self.set_text(conn="● 已连接 · 回合开始",
                              info=f"目标 {target or '—'}", hand="", action="点击空白处继续",
                              detail="发牌后会显示出牌建议。", extra="", note="")
                self.last_kind = kind
                return

            if kind == "select":
                self.set_text(conn="● 已连接 · 关卡选择", info="",
                              hand="", action="选择包厢后点「开始竞秘」",
                              detail="进入回合后显示建议。", extra="", note="")
                self.last_kind = kind
                return

            self.set_text(conn="● 已连接 · 未识别的界面",
                          info="", hand="", action="", detail="等待进入回合或桌边服务…",
                          extra=spvision.normtext("|".join(l["t"] for l in lines))[:90], note="")
            self.last_kind = kind
        except Exception as e:
            self.set_text(conn="● 识别出错", detail=str(e)[:160])
        finally:
            self.busy = False


def main():
    root = tk.Tk()
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
