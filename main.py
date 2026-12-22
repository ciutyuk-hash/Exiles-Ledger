"""Stashkeeper launcher (the app was called Exile's Ledger before).

Run with run.bat (Python) or as Stashkeeper.exe. Before loading the app it installs any
update that was downloaded last time (the "update_pending" folder).
"""
import os
import shutil
import sys

LAUNCHER_VERSION = 3


def base_dir() -> str:
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.abspath(__file__))


def apply_pending(base: str, app_dir: str):
    pending = os.path.join(base, "update_pending")
    new_code = os.path.join(pending, "exilesledger")
    if not os.path.isdir(new_code):
        return None
    target = os.path.join(app_dir, "exilesledger")
    old = target + ".old"
    if os.path.exists(old):
        shutil.rmtree(old)
    if os.path.exists(target):
        os.replace(target, old)
    try:
        shutil.move(new_code, target)
    except Exception:
        if os.path.exists(old) and not os.path.exists(target):
            os.replace(old, target)
        raise
    vfile = os.path.join(pending, "version.txt")
    version = open(vfile).read().strip() if os.path.exists(vfile) else "?"
    shutil.rmtree(pending, ignore_errors=True)
    shutil.rmtree(old, ignore_errors=True)
    return version


def main() -> None:
    base = base_dir()
    app_dir = os.path.join(base, "app") if getattr(sys, "frozen", False) else base
    applied, error = None, None
    try:
        applied = apply_pending(base, app_dir)
    except Exception as e:  # keep running the old version
        error = str(e)
    sys.path.insert(0, app_dir)
    from exilesledger.app import main as run_app
    run_app(base_dir=base, launcher=LAUNCHER_VERSION, applied=applied, apply_error=error)


if __name__ == "__main__":
    main()
