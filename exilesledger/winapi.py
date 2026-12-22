"""Small Windows helpers. Everything here falls back gracefully on other systems."""
from __future__ import annotations

import sys

IS_WINDOWS = sys.platform == "win32"

if IS_WINDOWS:
    import ctypes
    from ctypes import wintypes

    _user32 = ctypes.windll.user32


def make_dpi_aware() -> None:
    """Use real screen pixels so cursor positions are consistent on scaled displays."""
    if not IS_WINDOWS:
        return
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            _user32.SetProcessDPIAware()
        except Exception:
            pass


def clipboard_sequence() -> int | None:
    """Windows bumps this number on every clipboard change, even if the text is identical."""
    if not IS_WINDOWS:
        return None
    try:
        return int(_user32.GetClipboardSequenceNumber())
    except Exception:
        return None


def cursor_position() -> tuple[int, int] | None:
    if not IS_WINDOWS:
        return None
    pt = wintypes.POINT()
    if _user32.GetCursorPos(ctypes.byref(pt)):
        return pt.x, pt.y
    return None


def beep_ok() -> None:
    if IS_WINDOWS:
        try:
            import winsound
            winsound.MessageBeep(winsound.MB_OK)
        except Exception:
            pass


# ------------------------------------------------------------------ overlay helpers
GWL_EXSTYLE = -20
WS_EX_LAYERED = 0x00080000
WS_EX_TRANSPARENT = 0x00000020
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_NOACTIVATE = 0x08000000
WDA_EXCLUDEFROMCAPTURE = 0x00000011


def _top_hwnd(tk_window) -> int | None:
    if not IS_WINDOWS:
        return None
    try:
        tk_window.update_idletasks()
        hwnd = tk_window.winfo_id()
        top = _user32.GetAncestor(hwnd, 2)  # GA_ROOT: the real top-level window Tk wraps us in
        return top or hwnd
    except Exception:
        return None


def make_click_through(tk_window) -> bool:
    """Mouse clicks pass straight through the window to the game."""
    hwnd = _top_hwnd(tk_window)
    if not hwnd:
        return False
    try:
        get = getattr(_user32, "GetWindowLongPtrW", _user32.GetWindowLongW)
        put = getattr(_user32, "SetWindowLongPtrW", _user32.SetWindowLongW)
        style = get(hwnd, GWL_EXSTYLE)
        if not style & WS_EX_LAYERED:
            # Click-through needs a layered window. Tk's see-through colour normally makes it
            # layered already; adding the flag on its own would make the window invisible.
            return False
        put(hwnd, GWL_EXSTYLE, style | WS_EX_TRANSPARENT | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE)
        return True
    except Exception:
        return False


def exclude_from_capture(tk_window) -> bool:
    """Keep the overlay out of our own screenshots (Windows 10 2004 or newer)."""
    hwnd = _top_hwnd(tk_window)
    if not hwnd:
        return False
    try:
        return bool(_user32.SetWindowDisplayAffinity(hwnd, WDA_EXCLUDEFROMCAPTURE))
    except Exception:
        return False


def foreground_title() -> str | None:
    """Title of the active window, or None if it can't be read."""
    if not IS_WINDOWS:
        return None
    try:
        hwnd = _user32.GetForegroundWindow()
        n = _user32.GetWindowTextLengthW(hwnd)
        buf = ctypes.create_unicode_buffer(n + 1)
        _user32.GetWindowTextW(hwnd, buf, n + 1)
        return buf.value
    except Exception:
        return None


VK_CODES = {f"F{i}": 0x6F + i for i in range(1, 13)}


def start_hotkey(key_name: str, callback) -> bool:
    """Register a global hotkey (e.g. "F7") on a background thread. Returns False if taken."""
    if not IS_WINDOWS or key_name not in VK_CODES:
        return False
    import threading

    ok = threading.Event()
    failed = threading.Event()

    def loop():
        if not _user32.RegisterHotKey(None, 1, 0x4000, VK_CODES[key_name]):  # MOD_NOREPEAT
            failed.set()
            return
        ok.set()
        msg = wintypes.MSG()
        while _user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            if msg.message == 0x0312:  # WM_HOTKEY
                callback()

    threading.Thread(target=loop, daemon=True).start()
    for _ in range(50):
        if ok.is_set() or failed.is_set():
            break
        import time
        time.sleep(0.01)
    return ok.is_set()


def virtual_screen(tk_root) -> tuple[int, int, int, int]:
    """(x, y, width, height) covering every monitor."""
    if IS_WINDOWS:
        try:
            gm = _user32.GetSystemMetrics
            w, h = gm(78), gm(79)
            if w and h:
                return gm(76), gm(77), w, h
        except Exception:
            pass
    return 0, 0, tk_root.winfo_screenwidth(), tk_root.winfo_screenheight()


def make_no_activate(tk_window) -> bool:
    """Clicking or dragging the window doesn't take focus away from the game."""
    hwnd = _top_hwnd(tk_window)
    if not hwnd:
        return False
    try:
        get = getattr(_user32, "GetWindowLongPtrW", _user32.GetWindowLongW)
        put = getattr(_user32, "SetWindowLongPtrW", _user32.SetWindowLongW)
        put(hwnd, GWL_EXSTYLE, get(hwnd, GWL_EXSTYLE) | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE)
        return True
    except Exception:
        return False


def monitor_span(x: int, y: int, w: int, h: int) -> tuple[int, int] | None:
    """(left, right) edges of the monitor a screen rectangle is mostly on, or None if unknown."""
    if not IS_WINDOWS:
        return None
    try:
        class RECT(ctypes.Structure):
            _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long),
                        ("right", ctypes.c_long), ("bottom", ctypes.c_long)]

        class MONITORINFO(ctypes.Structure):
            _fields_ = [("cbSize", ctypes.c_ulong), ("rcMonitor", RECT), ("rcWork", RECT),
                        ("dwFlags", ctypes.c_ulong)]
        r = RECT(int(x), int(y), int(x + w), int(y + h))
        _user32.MonitorFromRect.restype = ctypes.c_void_p
        mon = _user32.MonitorFromRect(ctypes.byref(r), 2)      # MONITOR_DEFAULTTONEAREST
        info = MONITORINFO()
        info.cbSize = ctypes.sizeof(MONITORINFO)
        if mon and _user32.GetMonitorInfoW(ctypes.c_void_p(mon), ctypes.byref(info)):
            return info.rcMonitor.left, info.rcMonitor.right
    except Exception:
        pass
    return None


def dark_title_bar(tk_window) -> None:
    """Ask Windows 10/11 to draw this window's title bar in dark mode."""
    if not IS_WINDOWS:
        return
    try:
        tk_window.update_idletasks()
        hwnd = _user32.GetAncestor(tk_window.winfo_id(), 2) or tk_window.winfo_id()
        value = ctypes.c_int(1)
        for attr in (20, 19):  # DWMWA_USE_IMMERSIVE_DARK_MODE (new, then older builds)
            if ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(value),
                                                          ctypes.sizeof(value)) == 0:
                break
    except Exception:
        pass


def set_app_id(name: str) -> None:
    """Group the app under its own taskbar icon (not Python's)."""
    if IS_WINDOWS:
        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(name)
        except Exception:
            pass
