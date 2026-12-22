"""Stashkeeper - stash price overlay for Path of Exile 2."""
from __future__ import annotations

import base64
import logging
import logging.handlers
import os
import platform
import queue
import sys
import threading
import time
import tkinter as tk
from tkinter import ttk

from . import updater, winapi
from .pricing import PriceBook
from .store import Store
from .version import UPDATE_REPO, VERSION

UPDATE_EVERY = 6 * 3600
STARTUP_WINDOW = 120   # seconds after start in which an update is installed straight away
POLL_MS = 100
log = logging.getLogger("exilesledger")

# Colours
BG = "#17191e"        # log area
PANEL = "#1f2228"     # header / settings
LINE = "#2c3038"
FG = "#e8eaed"
MUTED = "#7f8794"
GREEN = "#4cd97b"
YELLOW = "#f2b84b"
RED = "#ff6b6b"
BLUE = "#8fb8ff"
LEVEL_COLOUR = {"ok": GREEN, "info": BLUE, "warn": YELLOW, "err": RED}
UI = "Segoe UI" if winapi.IS_WINDOWS else "DejaVu Sans"


class App:
    def __init__(self, root: tk.Tk, data_dir: str, base_dir: str | None = None,
                 applied: str | None = None, apply_error: str | None = None):
        self.root = root
        self.base_dir = base_dir or os.path.dirname(data_dir)
        self.pending_restart = None      # set once an update is downloaded
        self.update_busy = False
        self.last_update_check = 0.0
        self.data_dir = data_dir
        os.makedirs(data_dir, exist_ok=True)
        old_db, db = os.path.join(data_dir, "stasher.db"), os.path.join(data_dir, "ledger.db")
        if os.path.exists(old_db) and not os.path.exists(db):
            os.replace(old_db, db)      # settings from older versions
        self.store = Store(db)
        self.prices = PriceBook(os.path.join(data_dir, "price_cache"))
        self.events: queue.Queue = queue.Queue()
        self.league = self.store.get_setting("league") or ""
        self.loading = False
        self.overlay = None
        self._last_msg = None
        self._last_count = 1

        root.title("Stashkeeper")
        root.configure(bg=BG)
        root.geometry(self.store.get_setting("geometry3") or "500x700")
        root.minsize(380, 300)
        self._icon = make_icon_photo(64)
        self._icon_big = make_icon_photo(256)
        if self._icon:
            root.iconphoto(True, self._icon_big, self._icon)
        self._style()
        self._build_ui()
        self._build_settings()
        winapi.dark_title_bar(root)
        root.protocol("WM_DELETE_WINDOW", self.on_close)

        self.activity(f"Stashkeeper {VERSION} started")
        if applied:
            self.activity(f"Updated to version {applied}")
        if apply_error:
            self.activity(f"Couldn't install the downloaded update: {apply_error}", "err")
        if self.overlay and self.overlay.region and self.overlay.scale:
            x, y, w, h = self.overlay.region
            self.activity(f"Stash area: {w}x{h} at X={x} Y={y}, icon size {self.overlay.scale:.2f}", "info")
        if self.league:
            self.set_league(self.league)
        threading.Thread(target=self._bg_leagues, daemon=True).start()
        self.root.after(POLL_MS, self.poll)
        self.root.after(300, self._tick_status)
        # Look for an update straight away every time the app starts; one found now is
        # installed at once (the app has only just opened, so restarting disturbs nothing).
        self.started_at = time.time()
        self.root.after(500, self.check_updates)
        self.root.after(15000, self._remove_old_files)

    # ================================================================= look
    def _style(self) -> None:
        st = ttk.Style()
        st.theme_use("clam")
        st.configure(".", background=PANEL, foreground=FG, fieldbackground="#2a2e36",
                     bordercolor=LINE, lightcolor=PANEL, darkcolor=PANEL, font=(UI, 10))
        st.configure("TLabel", background=PANEL, foreground=FG)
        st.configure("Sub.TLabel", background=PANEL, foreground=MUTED)
        st.configure("TFrame", background=PANEL)
        st.configure("TLabelframe", background=PANEL, bordercolor=LINE)
        st.configure("TLabelframe.Label", background=PANEL, foreground=MUTED, font=(UI, 9, "bold"))
        st.configure("TButton", background="#2b2f37", foreground=FG, borderwidth=1, focusthickness=0,
                     padding=(10, 4))
        st.map("TButton", background=[("active", "#353a44"), ("disabled", "#23262c")],
               foreground=[("disabled", MUTED)])
        st.configure("TCheckbutton", background=PANEL, foreground=FG, indicatorbackground="#2a2e36",
                     indicatorforeground=GREEN)
        st.map("TCheckbutton", background=[("active", PANEL)],
               indicatorbackground=[("selected", "#2a2e36")])
        st.configure("TEntry", foreground=FG, insertcolor=FG)
        st.configure("TCombobox", foreground=FG, arrowcolor=FG, background="#2b2f37")
        st.map("TCombobox", fieldbackground=[("readonly", "#2a2e36")], foreground=[("readonly", FG)])
        st.configure("Horizontal.TScale", background=PANEL, troughcolor="#2a2e36")
        self.root.option_add("*TCombobox*Listbox.background", "#2a2e36")
        self.root.option_add("*TCombobox*Listbox.foreground", FG)
        self.root.option_add("*TCombobox*Listbox.selectBackground", "#3b4250")

    def _build_ui(self) -> None:
        head = tk.Frame(self.root, bg=PANEL, padx=10, pady=8)
        head.pack(fill="x")
        if self._icon:
            small = make_icon_photo(40)
            self._head_icon = small
            tk.Label(head, image=small, bg=PANEL).pack(side="left", padx=(0, 10))
        titles = tk.Frame(head, bg=PANEL)
        titles.pack(side="left", fill="x", expand=True)
        row = tk.Frame(titles, bg=PANEL)
        row.pack(anchor="w")
        tk.Label(row, text="Stashkeeper", bg=PANEL, fg=FG, font=(UI, 13, "bold")).pack(side="left")
        tk.Label(row, text=f"v{VERSION} beta · for Path of Exile 2", bg=PANEL, fg=MUTED,
                 font=(UI, 9)).pack(side="left", padx=6, pady=(4, 0))
        self.status = tk.Label(titles, text="● Starting…", bg=PANEL, fg=YELLOW, font=(UI, 10), anchor="w")
        self.status.pack(anchor="w")

        btns = tk.Frame(head, bg=PANEL)
        btns.pack(side="right", anchor="n")
        self.power_btn = self._icon_button(btns, "⏻", self._toggle_overlay, "Turn the overlay on/off (F7)")
        self._icon_button(btns, "⟳", lambda: self.load_prices(force=True), "Refresh prices now")
        self._icon_button(btns, "⚙", self.open_settings, "Settings")
        tk.Frame(self.root, bg=LINE, height=1).pack(fill="x")

        body = tk.Frame(self.root, bg=BG)
        body.pack(fill="both", expand=True)
        self.logbox = tk.Text(body, bg=BG, fg=GREEN, bd=0, highlightthickness=0, wrap="word",
                              font=(UI, 10), padx=8, pady=6, cursor="arrow", spacing1=2, spacing3=2)
        self.logbox.pack(fill="both", expand=True)
        self.logbox.tag_configure("time", foreground=MUTED)
        self.logbox.tag_configure("count", foreground=MUTED)
        for lvl, col in LEVEL_COLOUR.items():
            self.logbox.tag_configure(lvl, foreground=col, lmargin2=70)
        self.logbox.configure(state="disabled")

    def _icon_button(self, parent, glyph, cmd, tip):
        b = tk.Label(parent, text=glyph, bg=PANEL, fg=MUTED, font=(UI, 14), padx=6, cursor="hand2")
        b.pack(side="left")
        b.bind("<Button-1>", lambda e: cmd())
        b.bind("<Enter>", lambda e: (b.config(fg=FG), self._tip(tip)))
        b.bind("<Leave>", lambda e: (b.config(fg=self._btn_colour(b)), self._tip(None)))
        return b

    def _btn_colour(self, b) -> str:
        if b is self.power_btn and self.overlay and self.overlay.enabled:
            return GREEN
        return MUTED

    def _tip(self, text) -> None:
        self._tip_text = text

    # ============================================================ activity
    def activity(self, msg: str, level: str = "ok") -> None:
        """Add a line to the activity log (newest at the top)."""
        log.info("%s", msg)
        lb = self.logbox
        lb.configure(state="normal")
        if msg == self._last_msg:
            self._last_count += 1
            lb.delete("1.0", "2.0")
        else:
            self._last_msg, self._last_count = msg, 1
        lb.insert("1.0", "\n")
        if self._last_count > 1:
            lb.insert("1.0", f"  (x{self._last_count})", "count")
        lb.insert("1.0", msg, level)
        lb.insert("1.0", time.strftime("%H:%M:%S") + "   ", "time")
        if int(lb.index("end-1c").split(".")[0]) > 400:
            lb.delete("400.0", "end")
        lb.configure(state="disabled")

    def _tick_status(self) -> None:
        ov = self.overlay
        if ov is None:
            text, col = "Overlay packages missing - start with run.bat", RED
        elif not (ov.region and ov.scale):
            text, col = "Set up your stash area in ⚙ settings", YELLOW
        elif self.loading:
            text, col = "Loading prices…", YELLOW
        elif not self.prices.loaded_at:
            text, col = "No prices loaded", RED
        elif not ov.icons_ready:
            text, col = "Getting item icons…", YELLOW
        elif not ov.enabled:
            text, col = "Overlay off - press F7 in game", MUTED
        elif not ov.game_active and ov.only_game and winapi.IS_WINDOWS:
            text, col = "Waiting for PoE2 window", YELLOW
        else:
            text, col = "Watching your stash", GREEN
        self.status.config(text=f"● {text}", fg=col)
        self.power_btn.config(fg=self._btn_colour(self.power_btn))
        self.root.after(500, self._tick_status)

    def _toggle_overlay(self) -> None:
        if self.overlay:
            self.overlay.set_enabled(not (self.overlay.enabled or self.overlay.want_on))

    # ============================================================ settings
    def _build_settings(self) -> None:
        self.settings = tk.Toplevel(self.root)
        self.settings.withdraw()
        self.settings.title("Stashkeeper - settings")
        self.settings.configure(bg=PANEL)
        self.settings.protocol("WM_DELETE_WINDOW", self.settings.withdraw)
        if self._icon:
            self.settings.iconphoto(False, self._icon)
        page = ttk.Frame(self.settings, padding=12)
        page.pack(fill="both", expand=True)

        lg = ttk.LabelFrame(page, text="Prices", padding=8)
        lg.pack(fill="x", pady=(0, 8))
        ttk.Label(lg, text="League").pack(side="left")
        self.league_var = tk.StringVar(value=self.league)
        self.league_box = ttk.Combobox(lg, textvariable=self.league_var, width=26, state="readonly")
        self.league_box.pack(side="left", padx=6)
        self.league_box.bind("<<ComboboxSelected>>", lambda e: self.set_league(self.league_var.get()))
        self.refresh_btn = ttk.Button(lg, text="Refresh", command=lambda: self.load_prices(force=True))
        self.refresh_btn.pack(side="left")
        self.price_status = ttk.Label(page, text="Prices not loaded", style="Sub.TLabel")
        self.price_status.pack(anchor="w", pady=(0, 6))

        up = ttk.LabelFrame(page, text="Updates", padding=8)
        up.pack(fill="x", pady=(0, 8))
        ttk.Label(up, text=f"Version {VERSION}").pack(side="left")
        ttk.Button(up, text="Check now", command=lambda: self.check_updates(manual=True)).pack(side="left", padx=8)
        self.update_label = ttk.Label(up, style="Sub.TLabel",
                                      text="Updates install by themselves" if UPDATE_REPO else
                                      "Auto-update isn't connected to GitHub yet")
        self.update_label.pack(side="left")
        self.auto_var = tk.BooleanVar(value=self.store.get_setting("auto_update", "1") == "1")
        ttk.Checkbutton(page, text="Install updates automatically (off: the app only tells you when one is "
                                   "out - click Check now to install it)", variable=self.auto_var,
                        command=self._auto_changed).pack(anchor="w", pady=(0, 6))

        ov = ttk.Frame(page)
        ov.pack(fill="both", expand=True)
        try:
            from .overlay import OverlayController
        except ImportError as e:
            ttk.Label(ov, wraplength=500, justify="left", text=(
                "The price overlay needs three extra packages (opencv, numpy, mss).\n"
                f"Start the app with run.bat - it installs them.\n\n({e})")).pack(anchor="w")
            self.activity("Overlay packages missing - start the app with run.bat", "err")
        else:
            self.overlay = OverlayController(self, ov, self.data_dir)
        tabs = ttk.LabelFrame(page, text="Tabs it reads", padding=8)
        tabs.pack(fill="x", pady=(10, 0))
        ttk.Label(tabs, wraplength=520, justify="left", text=self._tabs_text()).pack(anchor="w")
        about = ttk.Frame(page)
        about.pack(fill="x", pady=(10, 0))
        ttk.Label(about, style="Sub.TLabel", wraplength=520, justify="left", text=(
            f"Stashkeeper {VERSION} for Path of Exile 2 · github.com/ciutyuk-hash/Stashkeeper\n"
            "Prices and item pictures from poe.ninja. Stashkeeper isn't affiliated with or endorsed by "
            "Grinding Gear Games in any way. It only looks at your screen and never touches the game.")
                  ).pack(anchor="w")
        self.settings.update_idletasks()
        winapi.dark_title_bar(self.settings)

    @staticmethod
    def _tabs_text() -> str:
        try:
            from .layouts import LayoutBook
            known = [l.name for l in LayoutBook().layouts]
        except Exception:  # noqa: BLE001
            known = []
        if not known:
            known = ["Currency", "Essences", "Fragments", "Runes", "Abyss", "Breach", "Delirium", "Verisium"]
        # The five Runes sub-tabs read better as one entry.
        runes = [k for k in known if k.startswith(("Runes", "Soul Cores", "Idols"))]
        others = [k for k in known if k not in runes]
        order = ["Currency", "Essences", "Fragments", "Abyss", "Breach", "Delirium", "Verisium"]
        others.sort(key=lambda k: order.index(k) if k in order else len(order))
        if runes:
            others.insert(min(2, len(others)), "Runes (all 5 sub-tabs, incl. Soul Cores and Idols)")
        return ("Known slot by slot - every item you have gets its price in its own slot, "
                "and empty slots never do:\n   " + ", ".join(others) + ".\n\n"
                "Other tabs (normal, premium, quad, fragments…) are left alone unless you turn off "
                "'Only price the special tabs' below. Then they're searched for item pictures, but "
                "prices there can be wrong: look-alike items get mixed up.\n\n"
                "Not priced: waystones, and rare or magic gear (their price depends on the mods).")

    def open_settings(self) -> None:
        s = self.settings
        s.deiconify()
        s.geometry(f"+{self.root.winfo_rootx() + 40}+{self.root.winfo_rooty() + 60}")
        s.lift()
        s.focus_force()

    # ============================================================== leagues
    def _bg_leagues(self) -> None:
        try:
            self.events.put(("leagues", self.prices.fetch_leagues()))
        except Exception as e:  # noqa: BLE001
            self.events.put(("log", (f"Couldn't get the league list from poe.ninja: {e}", "err")))
            if not self.league:
                self.events.put(("leagues", ["Standard"]))

    def set_league(self, league: str) -> None:
        changed = league != self.store.get_setting("league")
        self.league = league
        self.league_var.set(league)
        self.store.set_setting("league", league)
        self.activity(f"League: {league}", "info")
        self.load_prices(force=changed)

    # =============================================================== prices
    def load_prices(self, force: bool) -> None:
        if self.loading or not self.league:
            return
        self.loading = True
        self.refresh_btn.state(["disabled"])
        self.price_status.config(text="Loading prices…")
        self.activity("Loading prices from poe.ninja…", "info")
        if self.overlay:
            self.overlay.prices_loading()
        league = self.league

        def work():
            try:
                self.prices.load(league, force=force, progress=lambda n, t, typ: self.events.put(
                    ("price_progress", f"Loading prices {n}/{t} ({typ})…")))
                self.events.put(("prices_done", None))
            except Exception as e:  # noqa: BLE001
                self.events.put(("prices_failed", str(e)))

        threading.Thread(target=work, daemon=True).start()

    def _price_status_text(self) -> str:
        if not self.prices.loaded_at:
            return "Prices not loaded"
        age = int((time.time() - self.prices.loaded_at) / 60)
        rate = f"1 div = {self.prices.ex_per_div:,.1f} ex · " if self.prices.ex_per_div else ""
        n = len({id(p) for p in self.prices.general.values()}) + len(self.prices.uniques)
        return f"{rate}{n:,} prices · loaded {age} min ago"

    # =============================================================== events
    def poll(self) -> None:
        while True:
            try:
                kind, payload = self.events.get_nowait()
            except queue.Empty:
                break
            try:
                self._handle_event(kind, payload)
            except Exception:  # noqa: BLE001 - one bad event must not stop the app
                log.exception("error handling %s", kind)
        if time.time() - self.last_update_check > UPDATE_EVERY and not self.update_busy:
            self.check_updates()
        if self.pending_restart is not None and self._safe_to_restart():
            self._restart_for_update()
            return
        if self.prices.loaded_at and not self.loading:
            if time.time() - self.prices.loaded_at > 3600:
                self.load_prices(force=False)
            elif int(time.time() * 10) % 300 == 0:
                self.price_status.config(text=self._price_status_text())
        self.root.after(POLL_MS, self.poll)

    def _handle_event(self, kind: str, payload) -> None:
        if kind.startswith("ov_"):
            if self.overlay:
                self.overlay.handle(kind, payload)
        elif kind == "log":
            self.activity(*payload)
        elif kind == "update_ready":
            self.update_busy = False
            version, full_src = payload
            self.pending_restart = full_src or ""
            self.update_label.config(text=f"Version {version} downloaded - installs on restart")
            tried = self.store.get_setting("startup_update_tried")
            if time.time() - getattr(self, "started_at", 0) < STARTUP_WINDOW and tried != version:
                # Only once per version, so a broken update can't restart the app over and over.
                self.store.set_setting("startup_update_tried", version)
                self.activity(f"Update {version} downloaded - installing now", "info")
                self.root.after(300, self._restart_for_update)
            else:
                self.activity(f"Update {version} downloaded - restarting when you're not in the game", "info")
        elif kind == "update_done":
            self.update_busy = False
            if payload:
                self.update_label.config(text=payload)
        elif kind == "leagues":
            leagues = [lg for lg in payload if lg]
            self.league_box.config(values=leagues)
            if not self.league and leagues:
                self.set_league(leagues[0])
        elif kind == "price_progress":
            self.price_status.config(text=payload)
        elif kind == "prices_done":
            self.loading = False
            self.refresh_btn.state(["!disabled"])
            self.price_status.config(text=self._price_status_text())
            for typ, n in self.prices.counts.items():
                if n:
                    self.activity(f"Loaded {n} prices for {pretty_type(typ)}")
            for w in self.prices.warnings:
                self.activity(w, "warn")
            rate = self.prices.ex_per_div
            self.activity("Prices ready" + (f" · 1 div = {rate:,.1f} ex" if rate else "")
                          + f" (from {getattr(self.prices, 'source', 'poe.ninja')})")
            if self.overlay:
                self.overlay.on_prices_loaded()
                self.overlay.prices_ready()
        elif kind == "prices_failed":
            self.loading = False
            self.refresh_btn.state(["!disabled"])
            self.price_status.config(text="Couldn't load prices")
            self.activity(f"Couldn't load prices from poe.ninja: {payload}", "err")
            if self.overlay:
                self.overlay.window.toast("Couldn't load prices from poe.ninja", YELLOW, self.overlay.region, 4)

    def _remove_old_files(self) -> None:
        """Tidy up files left by older versions (PoE2 Stasher / Price Lens)."""
        if not updater.frozen():
            return
        import shutil
        me = os.path.normcase(os.path.abspath(sys.executable))
        removed = []
        for name in ("PoE2Stasher.exe", "PriceLens.exe"):
            p = os.path.join(self.base_dir, name)
            if os.path.exists(p) and os.path.normcase(p) != me:
                try:
                    os.remove(p)
                    removed.append(name)
                except OSError:
                    pass
        for folder in (os.path.join(self.base_dir, "app", "poe2stasher"),
                       os.path.join(self.base_dir, "update_full")):
            if os.path.isdir(folder):
                shutil.rmtree(folder, ignore_errors=True)
        if removed:
            self.activity(f"Removed old files: {', '.join(removed)}", "info")

    # ============================================================== updates
    def _auto_changed(self) -> None:
        on = bool(self.auto_var.get())
        self.store.set_setting("auto_update", "1" if on else "0")
        self.activity("Updates install automatically" if on else
                      "Automatic updates off - the app will only tell you when a new version is out", "info")

    def check_updates(self, manual: bool = False) -> None:
        self.last_update_check = time.time()
        if self.update_busy or self.pending_restart is not None:
            return
        if not UPDATE_REPO:
            if manual:
                self.activity("Auto-update isn't connected to GitHub yet", "warn")
            return
        self.update_busy = True
        self.activity("Checking for updates…", "info")
        post = self.events.put
        auto = self.store.get_setting("auto_update", "1") == "1"

        def work():
            try:
                rel = updater.check()
                if rel is None or not rel.newer:
                    current = rel.version if rel else VERSION
                    post(("log", (f"Already up to date ({VERSION} >= {current})", "ok")))
                    post(("update_done", f"Up to date · checked {time.strftime('%H:%M')}"))
                    return
                if not manual and not auto:
                    post(("log", (f"Version {rel.version} is out - ⚙ → Check now to install it", "warn")))
                    post(("update_done", f"Version {rel.version} is out - click Check now to install"))
                    return
                post(("log", (f"Update {rel.version} available - downloading…", "info")))
                if rel.needs_full:
                    if not updater.frozen():
                        post(("log", (f"Version {rel.version} needs the new Stashkeeper.exe - "
                                      f"download it from github.com/{UPDATE_REPO}/releases", "warn")))
                        post(("update_done", "New .exe available on GitHub"))
                        return
                    src = updater.install_full(rel, self.base_dir)
                    post(("update_ready", (rel.version, src)))
                else:
                    updater.install_code(rel, self.base_dir)
                    post(("update_ready", (rel.version, None)))
            except Exception as e:  # noqa: BLE001
                log.exception("update failed")
                post(("log", (f"Update check failed: {e}", "warn")))
                post(("update_done", "Update check failed - will try again later"))

        threading.Thread(target=work, daemon=True).start()

    def _safe_to_restart(self) -> bool:
        ov = self.overlay
        if ov is None or not ov.enabled:
            return True
        return not ov.game_active      # don't blink the overlay away mid-game

    def _restart_for_update(self) -> None:
        self.activity("Restarting to finish the update…", "info")
        self.root.update()
        try:
            updater.restart(self.base_dir, self.pending_restart or None)
        except Exception as e:  # noqa: BLE001
            log.exception("restart failed")
            self.activity(f"Couldn't restart for the update: {e} - it installs next time you start", "warn")
            self.pending_restart = None
            return
        self.on_close()

    def on_close(self) -> None:
        try:
            if self.overlay:
                self.overlay.enabled = False
            self.store.set_setting("geometry3", self.root.geometry())
        finally:
            self.root.destroy()


def pretty_type(typ: str) -> str:
    names = {"UncutGems": "uncut gems", "LineageSupportGems": "lineage gems", "SoulCores": "soul cores",
             "Ritual": "omens", "Delirium": "liquid emotions", "Breach": "catalysts",
             "Abyss": "abyssal bones", "UniqueSanctumRelics": "unique relics"}
    if typ in names:
        return names[typ]
    if typ.startswith("Unique"):
        return "unique " + typ[6:].lower()
    return typ.lower()


def make_icon_photo(size: int):
    """The chest icon (see branding.py)."""
    try:
        from .branding import photo
        return photo(size)
    except Exception:  # noqa: BLE001 - opencv missing
        return None


def _hand_over_to_new_exe(base: str) -> bool:
    """The app was renamed (Exile's Ledger -> Stashkeeper). If the old ExilesLedger.exe (or a
    shortcut to it) starts us while Stashkeeper.exe is there, start that one instead."""
    if not updater.frozen():
        return False
    me = os.path.basename(sys.executable).lower()
    new = os.path.join(base, "Stashkeeper.exe")
    if me == "stashkeeper.exe" or not os.path.exists(new):
        return False
    try:
        import subprocess
        subprocess.Popen([new], cwd=base, creationflags=0x00000008 | 0x00000200, close_fds=True)
        return True
    except OSError:
        return False


def main(base_dir: str | None = None, launcher: int = 1, applied: str | None = None,
         apply_error: str | None = None) -> None:
    base = base_dir or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    if _hand_over_to_new_exe(base):
        return
    winapi.make_dpi_aware()
    winapi.set_app_id("Stashkeeper")
    data = os.path.join(base, "data")
    os.makedirs(data, exist_ok=True)
    updater.CURRENT_LAUNCHER = launcher
    handler = logging.handlers.RotatingFileHandler(os.path.join(data, "exilesledger.log"),
                                                   maxBytes=1_000_000, backupCount=1, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    log.addHandler(handler)
    log.setLevel(logging.INFO)
    log.info("---- start %s (launcher %s): Windows %s, Python %s", VERSION, launcher,
             platform.version(), platform.python_version())
    root = tk.Tk()
    root.report_callback_exception = lambda *a: log.error("UI error", exc_info=a)
    App(root, data, base_dir=base, applied=applied, apply_error=apply_error)
    root.mainloop()
