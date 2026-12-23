"""Screen capture, card recognition and Windows OCR for the Scarlet Gambit overlay.

Card/template recognition is adapted from the MIT-licensed
Gloaming02/silverpalace-auto project (recog.py + templates/).
"""
from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import json
import os
import re
import subprocess
import tempfile

import numpy as np
from PIL import Image, ImageGrab

HERE = os.path.dirname(os.path.abspath(__file__))

_user32 = ctypes.windll.user32
_gdi32 = ctypes.windll.gdi32
_kernel32 = ctypes.windll.kernel32
_user32.SetProcessDPIAware()

_kernel32.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
_kernel32.OpenProcess.restype = wt.HANDLE
_kernel32.GetProcessTimes.argtypes = [wt.HANDLE] + [ctypes.POINTER(wt.FILETIME)] * 4
_kernel32.GetProcessTimes.restype = wt.BOOL
_kernel32.CloseHandle.argtypes = [wt.HANDLE]
_kernel32.CloseHandle.restype = wt.BOOL
_user32.GetWindowThreadProcessId.argtypes = [wt.HWND, ctypes.POINTER(wt.DWORD)]
_user32.GetWindowThreadProcessId.restype = wt.DWORD


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", wt.DWORD), ("biWidth", ctypes.c_long), ("biHeight", ctypes.c_long),
        ("biPlanes", wt.WORD), ("biBitCount", wt.WORD), ("biCompression", wt.DWORD),
        ("biSizeImage", wt.DWORD), ("biXPelsPerMeter", ctypes.c_long),
        ("biYPelsPerMeter", ctypes.c_long), ("biClrUsed", wt.DWORD), ("biClrImportant", wt.DWORD),
    ]


def find_game_window():
    """Return the first visible top-level window whose title contains SilverPalace."""
    found = []
    @ctypes.WINFUNCTYPE(ctypes.c_bool, wt.HWND, wt.LPARAM)
    def cb(h, lparam):
        if _user32.IsWindowVisible(h):
            b = ctypes.create_unicode_buffer(256)
            _user32.GetWindowTextW(h, b, 256)
            if "SilverPalace" in b.value:
                found.append((h, b.value))
        return True
    try:
        _user32.EnumWindows(cb, 0)
    except Exception:
        pass
    return found[0][0] if found else None


def window_session_id(hwnd):
    """Return an ID that changes when the window's process is restarted.

    Combining the process ID with its creation time avoids mistaking a reused
    PID for the same game run. ``None`` means Windows would not provide the
    information; callers must treat that as "unknown", not as a new session.
    """
    if os.name != "nt":
        return None
    pid = wt.DWORD()
    if not _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid)) or not pid.value:
        return None
    process = _kernel32.OpenProcess(0x1000, False, pid.value)  # QUERY_LIMITED_INFORMATION
    if not process:
        return None
    try:
        created, exited, kernel, user = (wt.FILETIME() for _ in range(4))
        if not _kernel32.GetProcessTimes(
                process, ctypes.byref(created), ctypes.byref(exited),
                ctypes.byref(kernel), ctypes.byref(user)):
            return None
        ticks = (created.dwHighDateTime << 32) | created.dwLowDateTime
        return f"{pid.value}:{ticks}"
    finally:
        _kernel32.CloseHandle(process)


def client_size(hwnd):
    r = wt.RECT()
    _user32.GetClientRect(hwnd, ctypes.byref(r))
    return int(r.right), int(r.bottom)


def capture_window(hwnd):
    """Capture the game's client area via PrintWindow (works while covered)."""
    w, h = client_size(hwnd)
    if w <= 0 or h <= 0:
        raise RuntimeError("window has no client area")
    hdc = _user32.GetDC(hwnd)
    mdc = _gdi32.CreateCompatibleDC(hdc)
    bmp = _gdi32.CreateCompatibleBitmap(hdc, w, h)
    old = _gdi32.SelectObject(mdc, bmp)
    # 3 = PW_RENDERFULLCONTENT (needed for many Chromium/UE windows)
    ok = _user32.PrintWindow(hwnd, mdc, 3)
    bmi = BITMAPINFOHEADER(ctypes.sizeof(BITMAPINFOHEADER), w, -h, 1, 32, 0, 0, 0, 0, 0, 0)
    buf = ctypes.create_string_buffer(w * h * 4)
    _gdi32.GetDIBits(mdc, bmp, 0, h, buf, ctypes.byref(bmi), 0)
    _gdi32.SelectObject(mdc, old)
    _gdi32.DeleteObject(bmp)
    _gdi32.DeleteDC(mdc)
    _user32.ReleaseDC(hwnd, hdc)
    im = Image.frombuffer("RGB", (w, h), buf, "raw", "BGRX", 0, 1).copy()
    ext = im.getextrema()
    if not ok or all(lo == hi == 0 for lo, hi in ext):
        # fall back to grabbing the screen area at the client origin
        rect = wt.RECT()
        _user32.GetWindowRect(hwnd, ctypes.byref(rect))
        pt = wt.POINT(0, 0)
        _user32.ClientToScreen(hwnd, ctypes.byref(pt))
        im = ImageGrab.grab(bbox=(pt.x, pt.y, pt.x + w, pt.y + h))
    return im


def capture_any_window():
    """Capture the game window for tests."""
    hwnd = find_game_window()
    if hwnd is None:
        raise RuntimeError("没有找到《白银之城》窗口（请先打开游戏，保持窗口化）")
    return capture_window(hwnd)


def read_hand(im):
    """im is a PIL window screenshot; returns list of dicts card/rank_conf/suit_conf."""
    import recog
    a = np.asarray(im.convert("RGB").resize((1920, 1080), Image.Resampling.LANCZOS))
    return recog.read_hand(a)


def prepare_ocr_image(im, path=None, scale=None):
    """Save a sharpened screenshot for Windows OCR and return (path, actual_scale)."""
    if path is None:
        fd, path = tempfile.mkstemp(prefix="scarlet_ocr_", suffix=".png")
        os.close(fd)
    if scale is None:
        # 1280x720 -> 2x works beautifully; never exceed ~2560px on the long edge.
        scale = max(1.0, min(2.0, 2560.0 / max(im.width, im.height)))
    size = (int(round(im.width * scale)), int(round(im.height * scale)))
    out = im.convert("RGB").resize(size, Image.Resampling.LANCZOS)
    out.save(path)
    return path, scale


def run_ocr(png_path, lang="zh-Hans-CN", timeout=25):
    """Run the bundled Windows OCR PowerShell script and return list of {t,x,y,w,h,cx,cy}."""
    script = os.path.join(HERE, "ocr.ps1")
    flags = 0x08000000 if os.name == "nt" else 0  # CREATE_NO_WINDOW
    cp = subprocess.run(
        ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", script, str(png_path), lang],
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=timeout, creationflags=flags,
    )
    txt = cp.stdout.decode("utf-8", "replace").lstrip("\ufeff").strip()
    if not txt:
        return []
    try:
        res = json.loads(txt)
    except Exception:
        return []
    if isinstance(res, dict):
        res = [res]
    lines = []
    for l in res:
        ws = l.get("w") or []
        if not ws:
            continue
        x0 = min(w["x"] for w in ws); y0 = min(w["y"] for w in ws)
        x1 = max(w["x"] + w["w"] for w in ws); y1 = max(w["y"] + w["h"] for w in ws)
        lines.append({"t": l.get("t", ""), "x": x0, "y": y0, "w": x1 - x0, "h": y1 - y0,
                      "cx": (x0 + x1) // 2, "cy": (y0 + y1) // 2})
    return lines


def ocr_from_pil(im, keep_path=None):
    """Run OCR; return lines with coordinates in the source (not upscaled) image."""
    path, f = prepare_ocr_image(im, keep_path)
    try:
        lines = run_ocr(path)
    finally:
        if keep_path is None:
            try:
                os.remove(path)
            except OSError:
                pass
    for l in lines:
        for k in ("x", "y", "w", "h", "cx", "cy"):
            l[k] = int(l[k] / f)
    return lines


def normtext(s: str) -> str:
    return re.sub(r"\s+", "", s or "").replace("　", "")


def screen_kind(lines) -> str:
    whole = "|".join(normtext(l["t"]) for l in lines)
    if "桌边服务" in whole:
        return "shop"
    if "回合开始" in whole:
        return "round_start"
    if ("出牌" in whole or "弃牌" in whole) and ("对方" in whole or "我方" in whole or "火漆印章" in whole):
        return "round"
    if "关卡选择" in whole:
        return "select"
    if "回合" in whole and ("对方" in whole or "对手" in whole):
        return "round"
    return "unknown"


def parse_round(lines) -> dict:
    """Pick target/score/play/discard counts out of the OCR result."""
    whole = "|".join(normtext(l["t"]) for l in lines)
    out = {"target": None, "current": None, "plays": None, "discards": None,
           "knowers": None, "seals": None, "round": None, "raw": whole}

    m = re.search(r"(?:对方|对手得分|对手)[：:]?\s*([0-9][0-9,]*)", whole)
    if m:
        out["target"] = int(m.group(1).replace(",", ""))
    m = re.search(r"我方[：:]?\s*([0-9][0-9,]*)", whole)
    if m:
        out["current"] = int(m.group(1).replace(",", ""))
    m = re.search(r"出牌[（(]\s*(\d+)", whole)
    if m:
        out["plays"] = int(m.group(1))
    m = re.search(r"弃牌[（(]\s*(\d+)", whole)
    if m:
        out["discards"] = int(m.group(1))
    m = re.search(r"知情者\s*(\d+)\s*/\s*(\d+)", whole)
    if m:
        out["knowers"] = (int(m.group(1)), int(m.group(2)))
    m = re.search(r"火.{0,3}印章\s*(\d+)\s*/\s*(\d+)", whole)
    if m:
        out["seals"] = (int(m.group(1)), int(m.group(2)))
    m = re.search(r"回合\s*(\d+)\s*[/／]\s*(\d+)", whole)
    if m:
        out["round"] = (int(m.group(1)), int(m.group(2)))
    return out


def parse_money(lines, width=None, height=None):
    """The top-left integer is the current Secret Clue balance (best effort)."""
    for l in lines:
        t = normtext(l.get("t", ""))
        if not re.fullmatch(r"\d{1,3}", t):
            continue
        if width and height and not (l.get("cx", 0) < width * 0.35 and l.get("cy", 0) < height * 0.22):
            continue
        return int(t)
    for l in lines:
        t = normtext(l.get("t", ""))
        if re.fullmatch(r"\d{1,3}", t):
            return int(t)
    return None
