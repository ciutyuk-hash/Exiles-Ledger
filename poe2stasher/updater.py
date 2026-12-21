"""Auto-update from GitHub Releases.

Every release on the GitHub repo carries:
  update.json                   {"version": "2.1.0", "launcher": 1}
  exilesledger-code.zip         just the app code (small) - used for most updates
                                (versions before 2.3.1 look for poe2stasher-code.zip instead)
  ExilesLedger-windows.zip         the whole app with ExilesLedger.exe - used when the .exe itself changed
                                (older releases called it PoE2Stasher-windows.zip)

Code updates are unpacked into "update_pending" and applied by the launcher on the next
start. Full updates are unpacked next to the app and swapped in by a small script once the
app has closed.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import zipfile

from .version import LAUNCHER, VERSION

# The launcher (.exe) actually running; set by the app at start.
CURRENT_LAUNCHER = LAUNCHER

API = "https://api.github.com/repos/{repo}/releases/latest"
UA = f"ExilesLedger/{VERSION}"
CODE_ZIPS = ("exilesledger-code.zip", "poe2stasher-code.zip")
FULL_ZIPS = ("ExilesLedger-windows.zip", "PriceLens-windows.zip", "PoE2Stasher-windows.zip")


def parse_version(v: str) -> tuple[int, ...]:
    parts = []
    for p in v.strip().lstrip("vV").split("."):
        digits = "".join(ch for ch in p if ch.isdigit())
        parts.append(int(digits) if digits else 0)
    return tuple(parts + [0] * (3 - len(parts)))


def _get(url: str, accept: str = "application/json", timeout: int = 20) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": accept})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def _download(url: str, dest: str, progress=None) -> None:
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/octet-stream"})
    with urllib.request.urlopen(req, timeout=60) as r, open(dest, "wb") as f:
        total = int(r.headers.get("Content-Length") or 0)
        done = 0
        while True:
            chunk = r.read(1 << 16)
            if not chunk:
                break
            f.write(chunk)
            done += len(chunk)
            if progress and total:
                progress(done, total)


class Release:
    def __init__(self, data: dict, info: dict):
        self.tag = data.get("tag_name", "")
        self.version = info.get("version") or self.tag.lstrip("vV")
        self.launcher = int(info.get("launcher", CURRENT_LAUNCHER))
        self.notes = (data.get("body") or "").strip()
        self.assets = {a["name"]: a["browser_download_url"] for a in data.get("assets", [])}

    @property
    def newer(self) -> bool:
        return parse_version(self.version) > parse_version(VERSION)

    @property
    def needs_full(self) -> bool:
        return self.launcher > CURRENT_LAUNCHER


def check(repo: str | None = None, api_base: str | None = None) -> Release | None:
    """Latest release on GitHub, or None if the repo isn't set up / has no releases."""
    from . import version
    repo = repo or version.UPDATE_REPO
    if not repo:
        return None
    url = (api_base or API).format(repo=repo)
    data = json.loads(_get(url))
    assets = {a["name"]: a["browser_download_url"] for a in data.get("assets", [])}
    info = {}
    if "update.json" in assets:
        info = json.loads(_get(assets["update.json"], accept="application/octet-stream"))
    return Release(data, info)


def frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def install_code(rel: Release, base_dir: str, progress=None) -> None:
    """Download the code zip and leave it ready in base_dir/update_pending for the next start."""
    url = next((rel.assets[n] for n in CODE_ZIPS if n in rel.assets), None)
    if not url:
        raise RuntimeError("this release has no code update zip")
    pending = os.path.join(base_dir, "update_pending")
    tmp = tempfile.mkdtemp(prefix="stasher-upd-")
    try:
        zpath = os.path.join(tmp, "code.zip")
        _download(url, zpath, progress)
        out = os.path.join(tmp, "unpacked")
        with zipfile.ZipFile(zpath) as z:
            _safe_extract(z, out)
        src = os.path.join(out, "poe2stasher")
        if not os.path.exists(os.path.join(src, "app.py")):
            raise RuntimeError("update zip doesn't contain the app code")
        if os.path.exists(pending):
            shutil.rmtree(pending)
        os.makedirs(pending)
        shutil.move(src, os.path.join(pending, "poe2stasher"))
        with open(os.path.join(pending, "version.txt"), "w") as f:
            f.write(rel.version)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def install_full(rel: Release, base_dir: str, progress=None) -> str:
    """Download the full Windows build; returns the folder to copy over the app after it exits."""
    url = next((rel.assets[n] for n in FULL_ZIPS if n in rel.assets), None)
    if not url:
        raise RuntimeError("this release has no Windows zip")
    stage = os.path.join(base_dir, "update_full")
    if os.path.exists(stage):
        shutil.rmtree(stage)
    os.makedirs(stage)
    zpath = os.path.join(stage, "full.zip")
    _download(url, zpath, progress)
    with zipfile.ZipFile(zpath) as z:
        _safe_extract(z, os.path.join(stage, "files"))
    os.remove(zpath)
    files = os.path.join(stage, "files")
    entries = os.listdir(files)
    if len(entries) == 1 and os.path.isdir(os.path.join(files, entries[0])):
        return os.path.join(files, entries[0])      # the zip has one top folder
    return files


def restart(base_dir: str, full_src: str | None = None) -> None:
    """Start the app again (after it closes). With full_src, copy the new build in first."""
    pid = os.getpid()
    if frozen():
        exe = sys.executable
        start = f'start "" "{exe}"'
    else:
        main = os.path.join(base_dir, "main.py")
        pyw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
        py = pyw if os.path.exists(pyw) else sys.executable
        start = f'start "" "{py}" "{main}"'
    if os.name != "nt":
        subprocess.Popen([sys.executable] + ([] if frozen() else [os.path.join(base_dir, "main.py")]))
        return
    lines = [
        "@echo off",
        ":wait",
        f'tasklist /FI "PID eq {pid}" | find "{pid}" >nul && (timeout /t 1 /nobreak >nul & goto wait)',
    ]
    if full_src:
        lines += [
            f'robocopy "{full_src}" "{base_dir}" /E /R:5 /W:1 /XD data /NFL /NDL /NJH /NJS >nul',
            f'rmdir /s /q "{os.path.join(base_dir, "update_full")}"',
        ]
    lines += [start, '(goto) 2>nul & del "%~f0"']
    bat = os.path.join(tempfile.gettempdir(), f"stasher_restart_{pid}.bat")
    with open(bat, "w") as f:
        f.write("\r\n".join(lines) + "\r\n")
    subprocess.Popen(["cmd", "/c", bat], creationflags=0x08000000)  # CREATE_NO_WINDOW


def _safe_extract(z: zipfile.ZipFile, dest: str) -> None:
    root = os.path.realpath(dest)
    for m in z.infolist():
        p = os.path.realpath(os.path.join(dest, m.filename))
        if not (p == root or p.startswith(root + os.sep)):
            raise RuntimeError("unsafe path in update zip")
    z.extractall(dest)
