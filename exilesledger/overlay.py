"""Screen overlay: recognise item icons in the open stash tab and show their price on top.

Like a price checker overlay: it only looks at the screen. It never clicks, presses keys
or reads the game's memory. Needs the game in windowed or borderless fullscreen.
"""
from __future__ import annotations

import base64
import collections
import logging
import os
import traceback
import threading
import time
import tkinter as tk
from tkinter import messagebox, ttk

import cv2
import mss
import numpy as np

from . import winapi
from .icons import IconLibrary
from .parser import norm
from .layouts import LayoutBook, slot_colour_share
from .scanner import DEFAULT_THRESHOLD, Detection, Scanner, find_scale
from .stacks import read_count, slot_around
from .stash_total import StashBook

log = logging.getLogger("exilesledger.overlay")

KEY = "#010203"          # colour that becomes see-through
HOTKEY = "F7"
MEASURE_EVERY = 15.0
STACK_REF_SCALE = 0.6496  # icon size of the screenshots the stack digits were taken from     # seconds between slow tab-size measurements while it is unknown
_MSS = getattr(mss, "MSS", None) or mss.mss
TAG_FONT = ("Segoe UI", 8, "bold")
PANEL_FONT = ("Segoe UI", 9)
PANEL_BOLD = ("Segoe UI", 9, "bold")
PANEL_BIG = ("Segoe UI", 20, "bold")
GOLD = "#ffcf4a"
GLOW = ("#ffcf4a", "#d9ac3a", "#a07d27", "#6b5319", "#3d300f")   # slot edge outwards
MIN_SLOT_COLOUR = 0.10   # stash items show their slot colour round the edge (real ones: 0.17+)
SAME_PATCH = 8.0    # biggest grey change in any ~slot-sized patch that still counts as "no change"
TOAST_FONT = ("Segoe UI", 11, "bold")
TOAST_BUSY, TOAST_OK, TOAST_OFF, TOAST_WARN = "#c8d6e5", "#7ee081", "#9a9a9a", "#ffcf4a"


def fmt_tag(ex: float, ex_per_div: float | None) -> str:
    if ex_per_div and ex >= ex_per_div:
        d = ex / ex_per_div
        return f"{d:,.0f} div" if d >= 100 else f"{d:.1f} div"
    if ex >= 100:
        return f"{ex:,.0f} ex"
    if ex >= 10:
        return f"{ex:.0f} ex"
    if ex >= 1:
        return f"{ex:.1f} ex"
    if ex < 0.01:
        return "<0.01 ex"
    return f"{ex:.2f} ex"


def fmt_value(ex: float, ex_per_div: float | None) -> tuple[str, str]:
    """(number, unit) for a label: divines from one divine up, exalted orbs below that."""
    if ex_per_div and ex >= ex_per_div:
        d = ex / ex_per_div
        return (f"{d:,.0f}" if d >= 100 else f"{d:.1f}" if d < 10 else f"{d:.0f}"), "div"
    if ex >= 100:
        return f"{ex:,.0f}", "ex"
    if ex >= 10:
        return f"{ex:.0f}", "ex"
    if ex >= 1:
        return f"{ex:.1f}", "ex"
    if ex < 0.01:
        return "<0.01", "ex"
    return f"{ex:.2f}", "ex"


def tag_colour(ex: float, ex_per_div: float | None) -> str:
    if ex_per_div and ex >= ex_per_div:
        return "#ffcf4a"   # a divine or more
    if ex >= 10:
        return "#ffffff"
    if ex >= 1:
        return "#c8d6e5"
    return "#8a8a8a"


def grab(sct, rect) -> np.ndarray:
    x, y, w, h = rect
    shot = sct.grab({"left": int(x), "top": int(y), "width": int(w), "height": int(h)})
    return np.ascontiguousarray(np.array(shot)[:, :, :3])


# ======================================================================== windows
class OverlayWindow:
    """A see-through, click-through window covering the screen with price tags on it."""

    def __init__(self, root: tk.Tk):
        self.root = root
        self.vx, self.vy, vw, vh = winapi.virtual_screen(root)
        self.vw, self.vh = vw, vh
        self.win = tk.Toplevel(root)
        self.win.withdraw()
        self.win.overrideredirect(True)
        self.win.attributes("-topmost", True)
        self.win.config(bg=KEY)
        try:
            self.win.attributes("-transparentcolor", KEY)
        except tk.TclError:
            self.win.attributes("-alpha", 0.85)
        self.win.geometry(f"{vw}x{vh}+{self.vx}+{self.vy}")
        self.canvas = tk.Canvas(self.win, bg=KEY, highlightthickness=0, width=vw, height=vh)
        self.canvas.pack(fill="both", expand=True)
        self.visible = False
        self.excluded = False
        self.click_through = False
        log.info("overlay window created at %s,%s size %sx%s", self.vx, self.vy, vw, vh)
        self._styled = False
        self._toast_after = None

    def _style(self) -> None:
        """Make the (now visible) window click-through and keep it out of screenshots."""
        if self._styled or not winapi.IS_WINDOWS:
            return
        self._styled = True
        try:
            self.win.update_idletasks()
            self.click_through = winapi.make_click_through(self.win)
            self.excluded = winapi.exclude_from_capture(self.win)
            log.info("overlay window styled: click_through=%s excluded=%s geometry=%s",
                     self.click_through, self.excluded, self.win.geometry())
        except tk.TclError:
            log.exception("styling overlay window failed")

    def show(self, tags: list[tuple]) -> None:
        """tags: (x, y, w, h, text, colour[, unit picture or unit text, gold line])."""
        c = self.canvas
        c.delete("price")
        for tag in tags:
            x, y, w, h, text, colour = tag[:6]
            pic = tag[6] if len(tag) > 6 else None
            line = tag[7] if len(tag) > 7 else False
            label = text if pic is None or not isinstance(pic, str) else f"{text} {pic}"
            img = pic if pic is not None and not isinstance(pic, str) else None
            pw = img.width() + 2 if img is not None else 0
            if self.excluded:
                # A strip along the bottom of the slot, like the game's own labels.
                cx, by = x + w / 2 - self.vx, y + h - 1 - self.vy
                t = c.create_text(cx - pw / 2, by, text=label, anchor="s", fill=colour,
                                  font=TAG_FONT, tags="price")
            else:
                # Our tags would show up in our own screenshots, so keep them in the top band
                # of the icon, which the matcher ignores.
                t = c.create_text(x + w - 1 - pw - self.vx, y + 1 - self.vy, text=label, anchor="ne",
                                  fill=colour, font=TAG_FONT, tags="price")
            x0, y0, x1, y1 = c.bbox(t)
            r = c.create_rectangle(x0 - 3, y0, x1 + pw + 2, y1 - 1, fill="#0d0d0d", outline="#3a3a3a",
                                   tags="price")
            c.tag_raise(t, r)
            if img is not None:
                c.create_image(x1 + 1, (y0 + y1) / 2, image=img, anchor="w", tags="price")
            if line:
                # A gold glow round the whole slot: bright on the edge, fading outwards.
                sx0, sy0, sx1, sy1 = x - self.vx, y - self.vy, x + w - self.vx, y + h - self.vy
                for k, col in enumerate(GLOW):
                    c.create_rectangle(sx0 - k, sy0 - k, sx1 + k, sy1 + k, outline=col, width=1, tags="price")
        self._update()

    def clear(self) -> None:
        self.canvas.delete("price")
        self._update()

    def toast(self, text: str | None, colour: str = "#e6e6e6", region=None,
              seconds: float | None = None) -> None:
        """Small notice above the stash, e.g. "Checking prices…" or "Prices ready"."""
        c = self.canvas
        c.delete("toast")
        if self._toast_after:
            self.root.after_cancel(self._toast_after)
            self._toast_after = None
        if text:
            if region:
                x, y, w, h = region
                cx, cy, anchor = x + w // 2, y - 8, "s"
                if cy < 40:
                    cy, anchor = y + 8, "n"
            else:
                cx, cy, anchor = self.root.winfo_screenwidth() // 2, 60, "n"
            t = c.create_text(cx - self.vx, cy - self.vy, text=text, anchor=anchor, fill=colour,
                              font=TOAST_FONT, tags="toast")
            x0, y0, x1, y1 = c.bbox(t)
            r = c.create_rectangle(x0 - 10, y0 - 4, x1 + 10, y1 + 4, fill="#101010", outline=colour,
                                   width=1, tags="toast")
            c.tag_raise(t, r)
            if seconds:
                self._toast_after = self.root.after(int(seconds * 1000), lambda: self.toast(None))
        self._update()

    def _update(self) -> None:
        if self.canvas.find_all():
            if not self.visible:
                self.win.deiconify()
                self.win.attributes("-topmost", True)
                self.visible = True
            self._style()
            self.win.lift()
        elif self.visible:
            self.win.withdraw()
            self.visible = False


class PanelWindow:
    """The whole-stash box: its own small window, which you can drag anywhere.

    Clicking it doesn't take focus from the game, and it is kept out of screenshots.
    """
    WIDTH = 250

    def __init__(self, root: tk.Tk, on_moved):
        self.root = root
        self.on_moved = on_moved
        self.win = tk.Toplevel(root)
        self.win.withdraw()
        self.win.overrideredirect(True)
        self.win.attributes("-topmost", True)
        self.win.config(bg="#4a4030")
        self.canvas = tk.Canvas(self.win, bg="#101010", highlightthickness=0, width=self.WIDTH, height=60,
                                cursor="fleur")
        self.canvas.pack(padx=1, pady=1)
        self.visible = False
        self._styled = False
        self._grab = None
        self.pos = None            # where the player put it (screen x, y), None = beside the stash
        for w in (self.canvas,):
            w.bind("<ButtonPress-1>", self._press)
            w.bind("<B1-Motion>", self._drag)
            w.bind("<ButtonRelease-1>", self._release)

    def _press(self, e):
        self._grab = (e.x_root - self.win.winfo_x(), e.y_root - self.win.winfo_y())

    def _drag(self, e):
        if self._grab:
            self.win.geometry(f"+{e.x_root - self._grab[0]}+{e.y_root - self._grab[1]}")

    def _release(self, e):
        if self._grab:
            self.pos = (e.x_root - self._grab[0], e.y_root - self._grab[1])
            self._grab = None
            self.win.geometry(f"+{self.pos[0]}+{self.pos[1]}")
            self.on_moved(self.pos)

    def show(self, rows: list[tuple], beside: tuple[int, int]) -> None:
        c = self.canvas
        c.delete("all")
        width = self.WIDTH
        cy = 10
        for left, right, colour, font in rows:
            if left == "---":
                c.create_line(10, cy + 3, width - 10, cy + 3, fill="#3a3a3a")
                cy += 9
                continue
            a = c.create_text(12, cy, text=left, anchor="nw", fill=colour, font=font,
                              width=width - 90 if right else width - 40)
            b0 = c.bbox(a)
            if right:
                c.create_text(width - 12, cy, text=right, anchor="ne", fill=colour, font=font)
            cy += (b0[3] - b0[1]) + 2
        c.create_text(width - 10, 8, text="⠿", anchor="ne", fill="#6a6a6a", font=PANEL_FONT)
        c.config(height=cy + 8)
        x, y = self.pos or beside
        self.win.geometry(f"{width + 2}x{cy + 10}+{int(x)}+{int(y)}")
        if not self.visible:
            self.win.deiconify()
            self.visible = True
        self.win.attributes("-topmost", True)
        self.win.lift()
        if not self._styled and winapi.IS_WINDOWS:
            self._styled = True
            self.win.update_idletasks()
            winapi.make_no_activate(self.win)
            winapi.exclude_from_capture(self.win)

    def hide(self) -> None:
        if self.visible:
            self.win.withdraw()
            self.visible = False


class RegionPicker:
    """Dark see-through layer over the screen: drag a box around the stash items."""

    def __init__(self, root: tk.Tk, on_done):
        self.on_done = on_done
        self.vx, self.vy, vw, vh = winapi.virtual_screen(root)
        self.win = tk.Toplevel(root)
        self.win.overrideredirect(True)
        self.win.attributes("-topmost", True)
        self.win.attributes("-alpha", 0.35)
        self.win.geometry(f"{vw}x{vh}+{self.vx}+{self.vy}")
        self.c = tk.Canvas(self.win, bg="black", highlightthickness=0, cursor="crosshair")
        self.c.pack(fill="both", expand=True)
        sw = root.winfo_screenwidth()
        self.c.create_text(sw // 2 - self.vx, 60 - self.vy, fill="white", font=("Segoe UI", 18, "bold"),
                           text="Drag a box around the item area of your stash (just the slots).\n"
                                "Press Esc to cancel.", justify="center")
        self.start = None
        self.rect = None
        self.c.bind("<ButtonPress-1>", self._press)
        self.c.bind("<B1-Motion>", self._drag)
        self.c.bind("<ButtonRelease-1>", self._release)
        self.win.bind("<Escape>", lambda e: self._finish(None))
        self.win.focus_force()

    def _press(self, e):
        self.start = (e.x, e.y)
        self.rect = self.c.create_rectangle(e.x, e.y, e.x, e.y, outline="#ffcf4a", width=3)

    def _drag(self, e):
        if self.start:
            self.c.coords(self.rect, *self.start, e.x, e.y)

    def _release(self, e):
        if not self.start:
            return
        x0, y0 = self.start
        x, y = min(x0, e.x), min(y0, e.y)
        w, h = abs(e.x - x0), abs(e.y - y0)
        if w < 60 or h < 60:
            self.c.delete(self.rect)
            self.start = None
            return
        self._finish((x + self.vx, y + self.vy, w, h))

    def _finish(self, rect):
        self.win.destroy()
        self.on_done(rect)


# ===================================================================== controller
class OverlayController:
    def __init__(self, app, page: ttk.Frame, data_dir: str):
        self.app = app
        self.root = app.root
        self.store = app.store
        self.data_dir = data_dir
        self.icons = IconLibrary(os.path.join(data_dir, "icons"))
        self.window = OverlayWindow(self.root)
        self.panel_win = PanelWindow(self.root, self._panel_moved)
        pos = self.store.get_setting("ov_panel_pos")
        if pos:
            try:
                self.panel_win.pos = tuple(int(v) for v in pos.split(","))
            except ValueError:
                pass

        reg = self.store.get_setting("ov_region")
        self.region = tuple(int(v) for v in reg.split(",")) if reg else None
        sc = self.store.get_setting("ov_scale")
        self.scale = float(sc) if sc else None
        self.enabled = False
        self.game_active = False
        self._last_dets: list = []
        self._hidden_area = None
        self.want_on = self.store.get_setting("ov_on", "0") == "1"   # turn on once ready
        self.icons_ready = False
        self.busy = False
        self._scanner: Scanner | None = None
        self._scanner_key = None
        self._layouts = None
        self.stash = StashBook(self.store)
        self._overrides = {}
        self._unit_pics = None
        self._lock = threading.Lock()
        self._worker_started = False

        self._build(page)
        if winapi.IS_WINDOWS:
            ok = winapi.start_hotkey(HOTKEY, lambda: self.app.events.put(("ov_toggle", None)))
            if not ok:
                self.hint.config(text=f"{HOTKEY} is used by another program - use the tick box instead.")
        self._update_labels()

    # ------------------------------------------------------------------ ui
    def _build(self, page: ttk.Frame) -> None:
        s = self.store
        steps = ttk.LabelFrame(page, text="Set up (once)", padding=8)
        steps.pack(fill="x")
        ttk.Label(steps, wraplength=520, justify="left", text=(
            "1. Play PoE2 in Windowed or Windowed Fullscreen (the overlay can't draw over exclusive fullscreen).\n"
            "2. Open your stash on the Currency tab with some currency in it.\n"
            "3. Click the button below, switch to the game, and drag a box around the stash item area. "
            "The app then works out how big icons are on your screen.")).pack(anchor="w")
        row = ttk.Frame(steps)
        row.pack(fill="x", pady=(6, 0))
        self.setup_btn = ttk.Button(row, text="Set up stash area…", command=self.setup_area)
        self.setup_btn.pack(side="left")
        ttk.Button(row, text="Test scan…", command=self.test_scan).pack(side="left", padx=6)
        ttk.Button(row, text="Show sample tags", command=self.sample_tags).pack(side="left")
        self.area_label = ttk.Label(steps, style="Sub.TLabel")
        self.area_label.pack(anchor="w", pady=(6, 0))

        use = ttk.LabelFrame(page, text="Use", padding=8)
        use.pack(fill="x", pady=8)
        self.on_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(use, text=f"Show prices on my stash (hotkey {HOTKEY} in game)", variable=self.on_var,
                        command=lambda: self.set_enabled(self.on_var.get())).grid(row=0, column=0, columnspan=4,
                                                                                    sticky="w")
        ttk.Label(use, text="Hide stacks worth less than").grid(row=1, column=0, sticky="w", pady=4)
        self.min_var = tk.StringVar(value=s.get_setting("ov_min_ex", "0"))
        e = ttk.Entry(use, textvariable=self.min_var, width=7)
        e.grid(row=1, column=1, sticky="w")
        e.bind("<FocusOut>", lambda ev: self._save_opts())
        e.bind("<Return>", lambda ev: self._save_opts())
        ttk.Label(use, text="ex").grid(row=1, column=2, sticky="w")
        ttk.Label(use, text="Match strictness").grid(row=2, column=0, sticky="w")
        saved = s.get_setting("ov_threshold")
        if saved in (None, "0.80"):      # 0.80 was the old default; 0.76 suits real stash art better
            saved = f"{DEFAULT_THRESHOLD:.2f}"
        self.thr_var = tk.DoubleVar(value=float(saved))
        ttk.Scale(use, from_=0.70, to=0.95, variable=self.thr_var, length=180,
                  command=lambda v: self._thr_moved()).grid(row=2, column=1, columnspan=2, sticky="w")
        self.thr_label = ttk.Label(use, style="Sub.TLabel")
        self.thr_label.grid(row=2, column=3, sticky="w", padx=6)
        self.game_only = tk.BooleanVar(value=s.get_setting("ov_game_only", "1") == "1")
        ttk.Checkbutton(use, text="Only while the PoE2 window is active", variable=self.game_only,
                        command=self._save_opts).grid(row=3, column=0, columnspan=4, sticky="w", pady=(4, 0))
        ttk.Label(use, text="Gold glow round stacks worth").grid(row=4, column=0, sticky="w", pady=4)
        self.hl_var = tk.StringVar(value=s.get_setting("ov_highlight_div", "1"))
        e = ttk.Entry(use, textvariable=self.hl_var, width=7)
        e.grid(row=4, column=1, sticky="w")
        e.bind("<FocusOut>", lambda ev: self._save_opts())
        e.bind("<Return>", lambda ev: self._save_opts())
        ttk.Label(use, text="div or more").grid(row=4, column=2, columnspan=2, sticky="w")
        self.panel_var = tk.BooleanVar(value=s.get_setting("ov_panel", "1") == "1")
        prow = ttk.Frame(use)
        prow.grid(row=5, column=0, columnspan=4, sticky="w", pady=(2, 0))
        ttk.Checkbutton(prow, text="Show the whole-stash value next to the stash", variable=self.panel_var,
                        command=self._save_opts).pack(side="left")
        ttk.Button(prow, text="Reset stash total", command=self._reset_stash).pack(side="left", padx=8)
        ttk.Button(prow, text="Put the box back", command=self._panel_reset).pack(side="left")
        self.known_var = tk.BooleanVar(value=s.get_setting("ov_known_only", "1") == "1")
        ttk.Checkbutton(use, text="Only price the special tabs (Currency, Essences, Runes, Abyss, Breach, "
                                  "Delirium, Verisium, Fragments)", variable=self.known_var,
                        command=self._save_opts).grid(row=6, column=0, columnspan=4, sticky="w", pady=(4, 0))
        ttk.Label(use, style="Sub.TLabel", wraplength=500, justify="left", text=(
            "Recommended. With this off, every other tab is searched for item pictures too. That works "
            "for currency-like items, but prices there can be wrong: look-alike items get mixed up and "
            "rare or magic gear is never priced.")).grid(row=7, column=0, columnspan=4, sticky="w")
        self.known_only = bool(self.known_var.get())
        self._thr_moved(save=False)
        self.thr = round(self.thr_var.get(), 2)          # plain copies the worker thread can read
        self.only_game = bool(self.game_only.get())

        info = ttk.Frame(page)
        info.pack(fill="x")
        self.scan_label = ttk.Label(info, text="")
        self.scan_label.pack(anchor="w")
        self.icon_label = ttk.Label(info, style="Sub.TLabel")
        self.icon_label.pack(anchor="w")
        self.hint = ttk.Label(info, style="Sub.TLabel", wraplength=520, justify="left", text=(
            "Each label shows what the whole stack is worth (the app reads the stack size). "
            "Gold text = a Divine or more; a gold glow round the slot marks stacks above your limit. Items poe.ninja doesn't "
            "price (rares, most bases) get no label. The box beside the stash adds up every tab you've opened. "
            "A small notice above your stash says when it's checking prices and when they're ready."))
        self.hint.pack(anchor="w", pady=(6, 0))

    def _thr_moved(self, save=True):
        v = round(self.thr_var.get(), 2)
        self.thr = v
        self.thr_label.config(text=f"{v:.2f}  (higher = fewer wrong tags, lower = finds more)")
        if save:
            self.store.set_setting("ov_threshold", f"{v:.2f}")

    def _save_opts(self):
        try:
            float(self.min_var.get() or 0)
            self.store.set_setting("ov_min_ex", self.min_var.get() or "0")
        except ValueError:
            self.min_var.set(self.store.get_setting("ov_min_ex", "0"))
        try:
            float(self.hl_var.get() or 0)
            self.store.set_setting("ov_highlight_div", self.hl_var.get() or "0")
        except ValueError:
            self.hl_var.set(self.store.get_setting("ov_highlight_div", "1"))
        self.store.set_setting("ov_panel", "1" if self.panel_var.get() else "0")
        self.known_only = bool(self.known_var.get())
        self.store.set_setting("ov_known_only", "1" if self.known_only else "0")
        if self.enabled:
            self._draw(self._last_dets, keep=True)

    def _reset_stash(self):
        if messagebox.askyesno("Reset stash total", "Forget the value of every tab you've opened?\n"
                               "The total builds up again as you open your tabs."):
            self.stash.reset()
            self._say("Stash total reset - open your tabs to build it up again", "info")
            if self.enabled:
                self._draw(self._last_dets, keep=True)
        self.only_game = bool(self.game_only.get())
        self.store.set_setting("ov_game_only", "1" if self.only_game else "0")

    def _update_labels(self) -> None:
        if self.region and self.scale:
            x, y, w, h = self.region
            self.area_label.config(text=f"Stash area set: {w}×{h} at ({x}, {y}), icon size {self.scale:.2f}")
        else:
            self.area_label.config(text="Stash area not set yet")

    def _say(self, msg: str, level: str = "ok") -> None:
        say = getattr(self.app, "activity", None)
        if say:
            say(msg, level)

    # ------------------------------------------------------------ events
    def handle(self, kind: str, payload) -> None:
        if kind == "ov_log":
            self._say(*payload)
        elif kind == "ov_toggle":
            self.set_enabled(not self.enabled)
        elif kind == "ov_dets":
            dets, secs = payload[:2]
            # A recognised special tab means the stash is open even with nothing priced on it,
            # so the whole-stash box stays up.
            self._stash_seen = payload[2] if len(payload) > 2 else bool(dets)
            self._draw(dets)
            n = len(dets)
            self.scan_label.config(text=f"Last scan: {n} priced item(s) recognised in {secs:.1f}s"
                                        f" · {time.strftime('%H:%M:%S')}")
        elif kind == "ov_rescale":
            self.scale = float(payload)
            self.store.set_setting("ov_scale", f"{self.scale:.4f}")
            with self._lock:
                self._scanner_key = None
            self._update_labels()
            self._say(f"Measured the stash tab: icon size corrected to {self.scale:.2f}", "info")
        elif kind == "ov_tab":
            layout_id, name, thumb, items = payload
            self.stash.record(layout_id, name, thumb, items)
            self._draw(self._last_dets, keep=True)
        elif kind == "ov_clear":
            self._last_dets = []
            self._stash_seen = False
            self.window.clear()
            self.panel_win.hide()
        elif kind == "ov_hide_area":
            self._hidden_area = payload
            self._draw(self._last_dets, keep=True)
        elif kind == "ov_unhide":
            self._hidden_area = None
            self._draw(self._last_dets, keep=True)
        elif kind == "ov_toast":
            text, colour, secs = payload
            if self.enabled or not text:
                self.window.toast(text, colour, self.region, secs)
        elif kind == "ov_inactive":
            self._last_dets = []
            self._stash_seen = False
            self.window.clear()
            self.panel_win.hide()
            self.window.toast(None)
        elif kind == "ov_icons":
            done, total, failed = payload
            if done >= total:
                if not self.icons_ready or failed:
                    self._say(f"Item icons ready ({total - failed:,})" + (f", {failed} failed to download" if failed else ""),
                              "warn" if failed else "ok")
                self.icons_ready = True
                msg = f"Item icons ready ({total - failed} downloaded" + (f", {failed} failed)" if failed else ")")
                self.icon_label.config(text=msg)
                if self.want_on and not self.enabled and self.region and self.scale:
                    self.set_enabled(True, quiet=True)
                    self.window.toast("Price overlay ready - open your stash", TOAST_OK, self.region, 3)
            else:
                self.icon_label.config(text=f"Downloading item icons from poe.ninja: {done}/{total}…")
                if self.want_on:
                    self.window.toast(f"Downloading item icons {done}/{total}…", TOAST_BUSY, self.region)
        elif kind == "ov_status":
            self.scan_label.config(text=payload)
        elif kind == "ov_calibrated":
            self._calibrated(*payload)
        elif kind == "ov_preview":
            self._show_preview(*payload)
        elif kind == "ov_restore":
            self.root.deiconify()
            self.busy = False

    def on_prices_loaded(self) -> None:
        prices = self.app.prices.all_prices()

        def work():
            todo = [p for p in prices if p.icon and not self.icons.have(p.icon)]
            total = len(todo)
            if total:
                self.app.events.put(("ov_log", (f"Downloading {total:,} item icons from poe.ninja…", "info")))
                self.app.events.put(("ov_icons", (0, total, 0)))
            last = [0.0]

            def prog(i, n):
                if time.time() - last[0] > 0.5:
                    last[0] = time.time()
                    self.app.events.put(("ov_icons", (i, n, 0)))
            failed = self.icons.download_missing(prices, prog)
            have = sum(1 for p in prices if p.icon and self.icons.have(p.icon))
            self.app.events.put(("ov_icons", (have + failed, have + failed, failed)))
            with self._lock:
                self._scanner_key = None   # rebuild with new prices/icons
        threading.Thread(target=work, daemon=True).start()

    # ------------------------------------------------------------ scanning
    def _entries(self, only_general=False, limit=None):
        prices = self.app.prices.all_prices()
        if only_general:
            uniq = {id(p) for vs in self.app.prices.uniques.values() for p in vs}
            prices = [p for p in prices if id(p) not in uniq]
            prices.sort(key=lambda p: p.listings, reverse=True)
        out = []
        for p in prices:
            if not p.icon:
                continue
            img = self.icons.load(p.icon)
            if img is not None:
                out.append((p, img))
            if limit and len(out) >= limit:
                break
        return out

    def _get_scanner(self) -> Scanner | None:
        thr = self.thr
        key = (self.scale, thr, self.app.prices.loaded_at, self.icons_ready)
        with self._lock:
            if self._scanner is not None and self._scanner_key == key:
                return self._scanner
        entries = self._entries()
        if not entries or not self.scale:
            return None
        sc = Scanner(entries, self.scale, threshold=thr)
        with self._lock:
            self._scanner, self._scanner_key = sc, key
        return sc

    @staticmethod
    def _with_counts(img, dets: list[Detection], offset=(0, 0)) -> list[Detection]:
        """Read the stack size of each item found by the normal search."""
        ox, oy = offset
        for d in dets:
            try:
                d.count = read_count(slot_around(img, d.x - ox, d.y - oy, d.w, d.h),
                                     self.scale / STACK_REF_SCALE) or 1
            except Exception:  # noqa: BLE001
                d.count = 1
        return dets

    def _known_tab(self, img, sc: Scanner, offset=(0, 0), state=None, keep_tab=False):
        """Prices for one of the special tabs whose slots we know, or None for any other tab.

        keep_tab: the mouse is over the stash, so a tooltip may hide part of it. Stay with the
        tab we last recognised instead of trying the full search (that made prices flicker).
        """
        if self._layouts is None:
            try:
                self._layouts = LayoutBook()
                log.info("tab layouts: %s", ", ".join(l.name for l in self._layouts.layouts))
            except Exception:  # noqa: BLE001
                log.exception("could not load tab layouts")
                self._layouts = LayoutBook(folder="")
        try:
            found = self._layouts.match(img, self.scale)
            if found is None and not keep_tab and state is not None \
                    and not self._layouts.knows_size(self.scale) \
                    and time.time() >= state.get("measure_at", 0):
                # The icon size from set-up may be well out (seen at 1920x1080): measure the
                # tab's true size once, then remember it.
                state["measure_at"] = time.time() + MEASURE_EVERY
                true = self._layouts.measure(img, self.scale)
                if true and abs(true / self.scale - 1) > 0.005:
                    found = self._layouts.match(img, self.scale)
            true = self._layouts.true_scale(self.scale)
            if true and abs(true / self.scale - 1) > 0.005 and state is not None \
                    and not state.get("rescaled"):
                state["rescaled"] = True
                log.info("tab size: icon size %.4f -> %.4f", self.scale, true)
                self.app.events.put(("ov_rescale", true))
            last = state.get("tab") if state is not None else None
            if found is None and keep_tab and last is not None:
                found = last
            if state is not None:
                state["tab"] = found
            if found is None:
                return None, None
            dets = self._layouts.detect(img, sc, self.scale, found) or []
        except Exception:  # noqa: BLE001
            log.exception("known-tab check failed")
            return None, None
        ox, oy = offset
        return [Detection(d.x + ox, d.y + oy, d.w, d.h, d.price, d.score, d.count) for d in dets], found[0].name

    def _unit_ex(self, name: str):
        """Today's price of one item, with the user's own overrides."""
        overrides = self._overrides
        if norm(name) in overrides:
            return overrides[norm(name)]
        current = self.app.prices.price_name(name)
        return current.unit_ex if current else None

    def _pictures(self):
        """Small divine and exalted orb pictures for the labels (made once, on the Tk thread)."""
        if self._unit_pics is not None:
            return self._unit_pics
        pics = {}
        for unit, name in (("div", "Divine Orb"), ("ex", "Exalted Orb")):
            p = self.app.prices.price_name(name)
            icon = self.icons.load(p.icon) if p and p.icon and self.icons.have(p.icon) else None
            if icon is None:
                continue
            size = 13
            small = cv2.resize(icon, (size, size), interpolation=cv2.INTER_AREA)
            if small.shape[2] == 4:      # flatten onto the label background
                a = small[:, :, 3:4].astype(np.float32) / 255
                small = (small[:, :, :3] * a + np.array([13, 13, 13]) * (1 - a)).astype(np.uint8)
            ok, png = cv2.imencode(".png", small)
            if ok:
                pics[unit] = tk.PhotoImage(data=base64.b64encode(png.tobytes()))
        if len(pics) == 2:
            self._unit_pics = pics
        return pics

    def _draw(self, dets: list[Detection], keep: bool = False) -> None:
        if not self.enabled:
            return
        self._last_dets = dets
        if not keep:
            self._hidden_area = None
        area = self._hidden_area
        rate = self.app.prices.ex_per_div
        self._overrides = self.store.overrides(self.app.league) if self.app.league else {}
        try:
            min_ex = float(self.min_var.get() or 0)
        except ValueError:
            min_ex = 0.0
        try:
            line_ex = float(self.hl_var.get() or 0) * (rate or 0)
        except ValueError:
            line_ex = 0.0
        pics = self._pictures()
        tags = []
        for d in dets:
            if area and not (d.x + d.w < area[0] or d.x > area[2] or d.y + d.h < area[1] or d.y > area[3]):
                continue        # under a tooltip
            # Always use today's price list, even for a tab remembered from before an update.
            unit = self._unit_ex(d.price.name)
            if unit is None:
                unit = d.price.unit_ex
            ex = unit * max(1, d.count)
            if ex is None or ex < min_ex:
                continue
            num, cur = fmt_value(ex, rate)
            tags.append((d.x, d.y, d.w, d.h, num, tag_colour(ex, rate), pics.get(cur, cur),
                         bool(line_ex) and ex >= line_ex))
        log.debug("draw: %d detections -> %d tags", len(dets), len(tags))
        if tags:
            self.window.show(tags)
        else:
            self.window.canvas.delete("price")
        self._draw_panel(bool(dets) or getattr(self, "_stash_seen", False))

    def _draw_panel(self, stash_open: bool) -> None:
        if not (stash_open and self.panel_var.get() and self.stash.tabs and self.region):
            self.panel_win.hide()
            return
        rate = self.app.prices.ex_per_div

        def val(ex):
            num, cur = fmt_value(ex, rate)
            return f"{num} {cur}"
        sm = self.stash.summary(self._unit_ex)
        rows = [("WHOLE STASH", "", "#9a9a9a", PANEL_BOLD),
                (val(sm["total"]), "", GOLD, PANEL_BIG),
                (f"{sm['count']} tab{'s' if sm['count'] != 1 else ''} opened so far", "", "#9a9a9a", PANEL_FONT)]
        if sm["current"]:
            rows += [("---", "", "", None), (f"This tab: {sm['current'][0]}", val(sm["current"][1]), "#e6e6e6",
                                             PANEL_BOLD)]
        rows += [("---", "", "", None), ("TABS", "", "#9a9a9a", PANEL_BOLD)]
        for name, value, cur in sm["tabs"][:8]:
            rows.append((("▸ " if cur else "") + name, val(value), GOLD if cur else "#d0d0d0", PANEL_FONT))
        if len(sm["tabs"]) > 8:
            rows.append((f"and {len(sm['tabs']) - 8} more", "", "#9a9a9a", PANEL_FONT))
        if sm["biggest"]:
            rows += [("---", "", "", None), ("BIGGEST STACKS", "", "#9a9a9a", PANEL_BOLD)]
            for name, count, value in sm["biggest"]:
                rows.append((f"{count} × {name}", val(value), "#d0d0d0", PANEL_FONT))
        self.panel_win.show(rows, self._beside_stash())

    def _beside_stash(self) -> tuple[int, int]:
        """Right of the stash on the same screen if there's room, else left of it."""
        x, y, w, h = self.region
        width = PanelWindow.WIDTH + 2
        span = winapi.monitor_span(x, y, w, h) or (self.window.vx, self.window.vx + self.window.vw)
        px = x + w + 14
        if px + width > span[1]:
            px = x - width - 14
        if px < span[0]:
            px = x + w - width - 6
        return px, y

    def _panel_moved(self, pos) -> None:
        self.store.set_setting("ov_panel_pos", f"{pos[0]},{pos[1]}")
        self._say("Stash box moved - it stays there (⚙ → Put the box back to undo)", "info")

    def _panel_reset(self) -> None:
        self.panel_win.pos = None
        self.store.set_setting("ov_panel_pos", "")
        if self.enabled:
            self._draw(self._last_dets, keep=True)

    def set_enabled(self, on: bool, quiet: bool = False) -> None:
        if on and not (self.region and self.scale):
            self.on_var.set(False)
            self.window.toast("Set up the stash area in Stashkeeper first", TOAST_WARN, None, 3)
            self.scan_label.config(text="Set up the stash area first (button above).")
            self._say("Set up the stash area first (⚙ settings)", "warn")
            return
        self.want_on = on
        self.store.set_setting("ov_on", "1" if on else "0")
        if on and not (self.app.prices.loaded_at and self.icons_ready):
            # Turn on by itself as soon as prices and icons are ready.
            self.on_var.set(True)
            self.window.toast("Loading prices… the overlay turns on when ready", TOAST_BUSY, self.region)
            self.scan_label.config(text="Waiting for prices and icons - turns on by itself")
            self._say("Overlay will turn on when prices and icons are ready", "info")
            return
        self.enabled = on
        self.on_var.set(on)
        log.info("overlay %s (region=%s scale=%s)", "ON" if on else "OFF", self.region, self.scale)
        self._say(f"Price overlay {'ON' if on else 'OFF'}", "ok" if on else "info")
        if not on:
            self.window.clear()
            self.panel_win.hide()
            self.window.toast("Price overlay OFF", TOAST_OFF, self.region, 1.5)
            self.scan_label.config(text="Overlay off")
        else:
            if not quiet:
                self.window.toast(f"Price overlay ON ({HOTKEY})", TOAST_OK, self.region, 1.5)
            self.scan_label.config(text="Overlay on - open your stash in game")
            if not self._worker_started:
                self._worker_started = True
                threading.Thread(target=self._worker, daemon=True).start()

    def prices_loading(self) -> None:
        if self.enabled or self.want_on:
            self.window.toast("Loading prices from poe.ninja…", TOAST_BUSY, self.region)

    def prices_ready(self) -> None:
        if self.enabled:
            ex_div = self.app.prices.ex_per_div
            self.window.toast("Prices updated" + (f" · 1 div = {ex_div:,.0f} ex" if ex_div else ""),
                              TOAST_OK, self.region, 2)

    def _worker(self) -> None:
        post = self.app.events.put
        state = {"shown": None, "prev": None, "showing": False, "idle_until": 0.0,
                 "last_title": None, "cache": collections.deque(maxlen=40),
                 "recent": collections.deque(maxlen=6), "busy_toast": False,
                 "hover_hidden": False}
        log.info("worker started")
        with _MSS() as sct:
            while True:
                try:
                    self._worker_step(sct, post, state)
                except Exception:  # noqa: BLE001 - keep the overlay alive whatever happens
                    log.error("worker error:\n%s", traceback.format_exc())
                    post(("ov_log", ("Overlay error - details in data\\exilesledger.log", "err")))
                    post(("ov_status", "Overlay error - see data\\exilesledger.log"))
                    time.sleep(2)

    @staticmethod
    def _thumb(img: np.ndarray) -> np.ndarray:
        return cv2.resize(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), (64, 64),
                          interpolation=cv2.INTER_AREA).astype(np.int16)

    def _mouse_in_region(self) -> bool:
        pos = winapi.cursor_position()
        if pos is None or not self.region:
            return False
        x, y, w, h = self.region
        return x <= pos[0] < x + w and y <= pos[1] < y + h

    @staticmethod
    def _changed_fraction(a, b) -> float:
        return float((np.abs(a - b) > 12).mean())

    def _changed_box(self, a, b):
        """Screen rectangle around the part of the stash that changed (e.g. a tooltip)."""
        ys, xs = np.nonzero(np.abs(a - b) > 12)
        if len(xs) == 0:
            return None
        x, y, w, h = self.region
        sx, sy = w / a.shape[1], h / a.shape[0]
        return (int(x + (xs.min() - 1) * sx), int(y + (ys.min() - 1) * sy),
                int(x + (xs.max() + 2) * sx), int(y + (ys.max() + 2) * sy))

    @staticmethod
    def _same(a, b) -> bool:
        """Do two stash pictures show the same thing? Compares small patches (about one slot),
        so a single item taken out or put in counts as a change; screen noise doesn't."""
        if a is None or b is None:
            return False
        d = np.abs(a - b).astype(np.float32)
        return float(cv2.resize(d, (16, 16), interpolation=cv2.INTER_AREA).max()) < SAME_PATCH

    @staticmethod
    def _diff(a, b) -> float:
        return 999.0 if a is None or b is None else float(np.abs(a - b).mean())

    @staticmethod
    def _report_tab(post, state, thumb, dets, img=None, offset=(0, 0)) -> None:
        """Tell the stash total what this tab holds (special tabs by name, others by look)."""
        found = state.get("tab")
        lay = found[0] if found else None
        if lay is None and img is not None:
            # Only items sitting in stash slots count; a stray match on the game world,
            # a menu or a shop doesn't belong in your stash total.
            ox, oy = offset
            dets = [d for d in dets
                    if slot_colour_share(slot_around(img, d.x - ox, d.y - oy, d.w, d.h)) >= MIN_SLOT_COLOUR]
        if lay is None and len(dets) < 2:
            return          # probably not a stash tab at all (stash closed, a menu…)
        items = [(d.price.name, d.count) for d in dets]
        post(("ov_tab", (lay.id if lay else None, lay.name if lay else None,
                         None if lay else thumb.astype(np.uint8), items)))

    def _hide(self, post, state) -> None:
        if state["showing"]:
            post(("ov_clear", None))
            state["showing"] = False
            # We were showing a tab, so this is most likely a tab switch: say we're on it.
            if not state["busy_toast"]:
                post(("ov_toast", ("Checking prices…", TOAST_BUSY, None)))
                state["busy_toast"] = True

    def _done_toast(self, post, state, n: int) -> None:
        if n:
            post(("ov_toast", (f"Prices ready · {n} item{'s' if n != 1 else ''}", TOAST_OK, 1.8)))
        elif state["busy_toast"]:
            post(("ov_toast", (None, None, None)))
        state["busy_toast"] = False

    def _worker_step(self, sct, post, state) -> None:
        if not self.enabled or not self.region or self.busy:
            state["shown"] = state["prev"] = None
            state["showing"] = False
            time.sleep(0.3)
            return
        if winapi.IS_WINDOWS and self.only_game:
            title = winapi.foreground_title() or ""
            if title != state["last_title"]:
                log.info("active window: %r", title)
                was = state["last_title"]
                state["last_title"] = title
                active = "path of exile" in title.lower()
                if was is None or active != ("path of exile" in (was or "").lower()):
                    self.game_active = active
                    post(("ov_log", ("Path of Exile 2 is active - watching your stash", "ok") if active else
                          ("Waiting for Path of Exile 2 to be in the foreground…", "warn")))
            if "path of exile" not in title.lower():
                if state["showing"] or state["busy_toast"]:
                    post(("ov_inactive", None))
                state["showing"] = state["busy_toast"] = False
                state["shown"] = state["prev"] = None
                time.sleep(0.4)
                return

        img = grab(sct, self.region)
        thumb = self._thumb(img)
        if self._same(thumb, state["shown"]):
            state["prev"] = thumb          # nothing changed: keep the tags we have
            if state["hover_hidden"]:
                post(("ov_unhide", None))  # tooltip gone again: show every tag
                state["hover_hidden"] = False
            time.sleep(0.1)
            return
        # Something changed. If the mouse is over the stash and only part of it changed, it's
        # an item tooltip (or an item being moved): keep the tags, just hide the ones covered.
        partial = state["shown"] is not None and self._changed_fraction(thumb, state["shown"]) < 0.6
        hover = partial and self._mouse_in_region()
        # The mouse has just left the stash after moving things about: count the tab again
        # quietly (labels stay up), so the whole-stash total catches up straight away.
        settle = partial and not hover and state.get("after_hover", False)
        if hover:
            box = self._changed_box(thumb, state["shown"])
            if box:
                post(("ov_hide_area", box))
                state["hover_hidden"] = True
        elif settle:
            if state["hover_hidden"]:
                post(("ov_unhide", None))
                state["hover_hidden"] = False
        else:
            # A different tab, the stash closing, …: old tags are wrong now.
            self._hide(post, state)
        if not self._same(thumb, state["prev"]):
            state["prev"] = thumb          # still changing (tab animation, mouse moving): wait
            time.sleep(0.06 if not hover else 0.12)
            return
        if time.time() < state["idle_until"]:
            time.sleep(0.1)
            return

        sc = self._get_scanner()
        if sc is None:
            log.info("no scanner yet (prices loaded=%s, icons ready=%s)",
                     bool(self.app.prices.loaded_at), self.icons_ready)
            post(("ov_status", "Waiting for prices and item icons…"))
            time.sleep(1)
            return
        # Remembered tabs depend only on how items are recognised (icon size, strictness),
        # not on prices, so they survive the hourly price update.
        key = (self.scale, self.thr)
        offset = (self.region[0], self.region[1])

        # Seen this exact tab before? Show its tags straight away.
        for c_thumb, c_key, c_dets, c_tab in state["cache"]:
            if c_key == key and self._same(thumb, c_thumb):
                state["tab"] = c_tab
                if not hover:
                    state["after_hover"] = False
                post(("ov_dets", (c_dets, 0.0, c_tab is not None or bool(c_dets))))
                if not hover:
                    self._report_tab(post, state, thumb, c_dets, img, offset)
                state["shown"], state["showing"] = thumb, bool(c_dets)
                state["hover_hidden"] = False
                if hover or settle:
                    return          # just the mouse moving about: no notice
                self._done_toast(post, state, len(c_dets) if len(c_dets) >= 2 or state["busy_toast"] else 0)
                if len(c_dets) >= 2:
                    post(("ov_log", (f"Tab seen before - {len(c_dets)} prices shown instantly", "ok")))
                return

        if hover:
            # Mouse resting on the stash: quietly refresh the tags (an item may have moved).
            t0 = time.time()
            dets, _tab = self._known_tab(img, sc, offset, state, keep_tab=True)
            known = dets is not None
            if dets is None and self.known_only:
                dets = []
            if dets is None:
                dets = self._with_counts(img, sc.finish(sc.candidates(sc.prepare(img)), offset), offset)
            log.info("quiet rescan (mouse over stash): %d items in %.2fs", len(dets), time.time() - t0)
            post(("ov_dets", (dets, time.time() - t0, known or bool(dets))))
            state["shown"], state["showing"] = thumb, bool(dets)
            state["hover_hidden"] = False
            state["after_hover"] = True
            return

        if settle:
            # Nothing covers the stash now: recount it and update the whole-stash total.
            t0 = time.time()
            dets, _tab = self._known_tab(img, sc, offset, state)
            known = dets is not None
            if dets is None and self.known_only:
                dets = []
            if dets is None:
                dets = self._with_counts(img, sc.finish(sc.candidates(sc.prepare(img)), offset), offset)
            log.info("recount after moving items: %d items in %.2fs", len(dets), time.time() - t0)
            post(("ov_dets", (dets, time.time() - t0, known or bool(dets))))
            self._report_tab(post, state, thumb, dets, img, offset)
            state["shown"], state["showing"] = thumb, bool(dets)
            state["cache"].append((thumb, key, dets, state.get("tab")))
            state["after_hover"] = False
            return

        t0 = time.time()
        state["after_hover"] = False
        dets, tab = self._known_tab(img, sc, offset, state)
        if dets is not None:
            # A special tab we know slot by slot (Currency, Essences, Runes…): quick and exact.
            log.info("known tab %s: %d items in %.2fs: %s", tab, len(dets), time.time() - t0,
                     ", ".join(d.price.name for d in dets[:10]))
            post(("ov_dets", (dets, time.time() - t0, True)))
            self._report_tab(post, state, thumb, dets, img, offset)
            state["shown"], state["showing"] = thumb, bool(dets)
            state["cache"].append((thumb, key, dets, state.get("tab")))
            self._done_toast(post, state, len(dets) if len(dets) >= 2 or state["busy_toast"] else 0)
            if len(dets) >= 2:
                post(("ov_log", (f"{tab} tab: priced {len(dets)} items in {time.time() - t0:.1f}s", "ok")))
            if dets:
                state["recent"].append({d.price.category for d in dets})
            state["idle_until"] = time.time()
            return
        if self.known_only:
            # Not one of the special tabs, and the player only wants those priced.
            post(("ov_dets", ([], time.time() - t0)))
            state["shown"], state["showing"] = thumb, False
            self._done_toast(post, state, 0)
            state["idle_until"] = time.time() + 0.5
            return
        prep = sc.prepare(img)
        likely_cats = {"Currency"} | {c for cats in state["recent"] for c in cats}
        first = [t for t in sc.templates if t.price.category in likely_cats]
        rest = [t for t in sc.templates if t.price.category not in likely_cats]
        cands = sc.candidates(prep, first)
        dets = self._with_counts(img, sc.finish(cands, offset), offset)
        if dets:
            post(("ov_dets", (dets, time.time() - t0)))
            state["showing"] = True
            if len(dets) >= 2 and not state["busy_toast"] and rest:
                post(("ov_toast", ("Checking prices…", TOAST_BUSY, None)))
                state["busy_toast"] = True
        t1 = time.time()
        # Before the slower full check, make sure the player hasn't moved on already.
        if not self._same(self._thumb(grab(sct, self.region)), thumb):
            state["prev"] = None
            return
        cands += sc.candidates(prep, rest)
        dets = self._with_counts(img, sc.finish(cands, offset), offset)
        log.info("scan: %d likely + %d other icons, %.2fs + %.2fs, %d items: %s", len(first), len(rest),
                 t1 - t0, time.time() - t1, len(dets), ", ".join(d.price.name for d in dets[:10]))
        post(("ov_dets", (dets, time.time() - t0)))
        self._report_tab(post, state, thumb, dets, img, offset)
        state["shown"], state["showing"] = thumb, bool(dets)
        state["cache"].append((thumb, key, dets, state.get("tab")))
        self._done_toast(post, state, len(dets) if len(dets) >= 2 or state["busy_toast"] else 0)
        if len(dets) >= 2:
            post(("ov_log", (f"Priced {len(dets)} items in {time.time() - t0:.1f}s", "ok")))
        if dets:
            state["recent"].append({d.price.category for d in dets})
        # Nothing found: probably not a stash tab. Look again a little later.
        state["idle_until"] = time.time() + (0.0 if len(dets) >= 2 else 0.8)

    # ---------------------------------------------------------- calibration
    def _check_ready(self) -> bool:
        if not self.app.prices.loaded_at:
            messagebox.showinfo("Overlay", "Prices haven't loaded yet - wait a moment and try again.")
            return False
        if not self._entries(only_general=True, limit=5):
            messagebox.showinfo("Overlay", "Item icons are still downloading - wait for them to finish.")
            return False
        return True

    def setup_area(self) -> None:
        if self.busy or not self._check_ready():
            return
        if not messagebox.askokcancel(
                "Set up stash area",
                "After you press OK, this window hides for 3 seconds.\n\n"
                "Switch to PoE2 with your Currency tab open. A dark layer then appears: "
                "drag a box around the stash slots."):
            return
        self.busy = True
        self.window.clear()
        self.panel_win.hide()
        self.root.withdraw()
        self.root.after(3000, lambda: RegionPicker(self.root, self._picked))

    def _picked(self, rect) -> None:
        if rect is None:
            self.root.deiconify()
            self.busy = False
            return
        entries = self._entries(only_general=True, limit=180)

        def work():
            time.sleep(0.3)
            with _MSS() as sct:
                img = grab(sct, rect)
            cv2.imwrite(os.path.join(self.data_dir, "calibration.png"), img)
            self.app.events.put(("ov_restore", None))
            self.app.events.put(("ov_status", "Working out icon size… (up to a minute)"))
            scale, n = find_scale(img, entries, progress=lambda i, t: self.app.events.put(
                ("ov_status", f"Working out icon size… {i}/{t}")))
            try:
                # The Currency tab is open: its frames give the exact size, better than icons.
                true = LayoutBook().measure(img, scale)
                if true:
                    log.info("set-up: icon size %.4f, tab measured %.4f", scale, true)
                    scale = true
            except Exception:  # noqa: BLE001
                log.exception("tab size measurement failed")
            self.app.events.put(("ov_calibrated", (rect, scale, n)))
        threading.Thread(target=work, daemon=True).start()

    def _calibrated(self, rect, scale, n) -> None:
        self.busy = False
        if n < 3:
            self.scan_label.config(text="Set up failed")
            self._say(f"Stash set up failed - only {n} item(s) recognised", "err")
            messagebox.showwarning(
                "Set up stash area",
                f"I could only recognise {n} item(s), so I can't tell how big icons are.\n\n"
                "Make sure the Currency tab with a few different orbs was open and the box "
                "covered the slots, then try again. (Saved what I saw as data\\calibration.png.)")
            return
        self.region, self.scale = tuple(rect), scale
        self.store.set_setting("ov_region", ",".join(str(int(v)) for v in rect))
        self.store.set_setting("ov_scale", f"{scale:.4f}")
        with self._lock:
            self._scanner_key = None
        self._update_labels()
        self.scan_label.config(text=f"Set up done: recognised {n} items")
        self._say(f"Stash area set: {rect[2]}x{rect[3]} at X={rect[0]} Y={rect[1]}, icon size {scale:.2f}")
        messagebox.showinfo("Set up stash area",
                            f"Done - recognised {n} items.\n\nTick 'Show prices on my stash' or press "
                            f"{HOTKEY} in game to turn the overlay on.")

    def sample_tags(self) -> None:
        """Draw a few fake tags over the stash area for 6 seconds, to check the overlay shows."""
        if not self.region:
            messagebox.showinfo("Overlay", "Set up the stash area first.")
            return
        x, y, w, h = self.region
        cell = max(30, int(min(w, h) / 12))
        rate = self.app.prices.ex_per_div or 300
        samples = [0.5, 4.2, 35, rate * 1.6]
        pics = self._pictures()
        tags = []
        for i, ex in enumerate(samples):
            num, cur = fmt_value(ex, rate)
            tags.append((x + cell * (1 + i * 2), y + cell, cell, cell, num, tag_colour(ex, rate),
                         pics.get(cur, cur), ex >= rate))
        tags.append((x + w // 2 - 80, y + h // 2, 160, 30, "Stashkeeper overlay test", "#ffcf4a"))
        self.window.show(tags)
        log.info("sample tags shown")
        info = []
        if winapi.IS_WINDOWS:
            info.append("click-through on" if self.window.click_through else "click-through OFF")
            info.append("hidden from screenshots" if self.window.excluded else "NOT hidden from screenshots")
        self.scan_label.config(text="Sample tags shown over your stash area for 6 seconds"
                                    + (f" ({', '.join(info)})" if info else ""))
        self.root.after(6000, lambda: None if self.enabled else self.window.clear())

    def test_scan(self) -> None:
        if self.busy or not (self.region and self.scale):
            if not self.busy:
                messagebox.showinfo("Test scan", "Set up the stash area first.")
            return
        if not self._check_ready():
            return
        self.busy = True
        self.window.clear()
        self.panel_win.hide()
        self.root.withdraw()

        def work():
            time.sleep(2.0)
            with _MSS() as sct:
                img = grab(sct, self.region)
            self.app.events.put(("ov_restore", None))
            sc = self._get_scanner()
            t0 = time.time()
            dets, tab = self._known_tab(img, sc) if sc else (None, None)
            if dets is None and self.known_only:
                dets = []
                self.app.events.put(("ov_log", ("Test scan: not one of the special tabs - nothing priced "
                                                "(see 'Only price the special tabs' in settings)", "info")))
            if dets is None:
                dets = self._with_counts(img, sc.scan(img, (0, 0))) if sc else []
            else:
                self.app.events.put(("ov_log", (f"Test scan: this is the {tab} tab (known layout)", "info")))
            self.app.events.put(("ov_preview", (img, dets, time.time() - t0)))
        threading.Thread(target=work, daemon=True).start()

    def _show_preview(self, img, dets, secs) -> None:
        rate = self.app.prices.ex_per_div
        out = img.copy()
        for d in dets:
            cv2.rectangle(out, (d.x, d.y), (d.x + d.w, d.y + d.h), (74, 207, 255), 1)
            cv2.putText(out, f"{d.price.name[:18]} {fmt_tag(d.price.unit_ex, rate)}", (d.x, d.y + d.h + 11),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.35, (255, 255, 255), 1, cv2.LINE_AA)
        h, w = out.shape[:2]
        f = min(1.0, 900 / w, 700 / h)
        if f < 1:
            out = cv2.resize(out, None, fx=f, fy=f, interpolation=cv2.INTER_AREA)
        try:   # keep copies so problems can be shared and looked at (the last 10 scans)
            folder = os.path.join(self.data_dir, "test_scans")
            os.makedirs(folder, exist_ok=True)
            stamp = time.strftime("%Y-%m-%d_%H-%M-%S")
            cv2.imwrite(os.path.join(folder, f"{stamp}.png"), img)
            cv2.imwrite(os.path.join(folder, f"{stamp}_marked.png"), out)
            scans = sorted(f for f in os.listdir(folder) if f.endswith(".png"))
            for old in scans[:-20]:
                os.remove(os.path.join(folder, old))
            self._say(f"Test scan saved in data\\test_scans ({stamp})", "info")
        except Exception:  # noqa: BLE001
            pass
        ok, png = cv2.imencode(".png", out)
        top = tk.Toplevel(self.root)
        top.title(f"Test scan - {len(dets)} items recognised in {secs:.1f}s")
        photo = tk.PhotoImage(data=base64.b64encode(png.tobytes()))
        lbl = ttk.Label(top, image=photo)
        lbl.image = photo
        lbl.pack()
        names = ", ".join(sorted({d.price.name for d in dets})[:30]) or "nothing"
        ttk.Label(top, text=f"Recognised: {names}", wraplength=880, padding=6).pack(anchor="w")
