"""Build Stashkeeper.exe and the release files.

    python build.py

Makes:
  dist/Stashkeeper/                  the app: Stashkeeper.exe + app/ (code) + data/ (copied if present)
  release/Stashkeeper-windows.zip    the whole app, for new users and for .exe updates
  release/exilesledger-code.zip     just the code, for normal auto-updates
  release/update.json               version info the app checks
"""
import ast
import json
import os
import re
import shutil
import subprocess
import sys
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
PKG = os.path.join(HERE, "exilesledger")
DIST = os.path.join(HERE, "dist", "Stashkeeper")
REL = os.path.join(HERE, "release")


def read_version():
    src = open(os.path.join(PKG, "version.py"), encoding="utf-8").read()
    version = re.search(r'VERSION\s*=\s*"([^"]+)"', src).group(1)
    launcher = int(re.search(r"LAUNCHER\s*=\s*(\d+)", src).group(1))
    return version, launcher


def imports_used_by_app():
    """Every outside module the app code imports, so the .exe ships with it."""
    mods = set()
    for name in os.listdir(PKG):
        if not name.endswith(".py"):
            continue
        tree = ast.parse(open(os.path.join(PKG, name), encoding="utf-8").read())
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                mods.update(a.name for a in node.names)
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                mods.add(node.module)
                # "from tkinter import ttk" may name a submodule
                mods.update(f"{node.module}.{a.name}" for a in node.names if a.name[:1].islower())
    import importlib.util
    out = []
    for m in sorted(mods):
        if m.startswith(("exilesledger", "__future__")):
            continue
        try:
            if importlib.util.find_spec(m) is None:
                continue
        except (ImportError, ValueError):
            continue        # e.g. a function name, not a module
        out.append(m)
    return out


LEGACY_SHIM = '''"""Left from older versions (PoE2 Stasher / Price Lens). An old .exe that is still
around loads this; it just starts Stashkeeper.exe instead. Stashkeeper deletes it later."""
import os
import subprocess
import sys


def main(**kwargs):
    base = kwargs.get("base_dir") or os.path.dirname(os.path.abspath(sys.executable))
    new = os.path.join(base, "Stashkeeper.exe" if os.name == "nt" else "Stashkeeper")
    if os.path.exists(new) and os.path.normcase(os.path.abspath(sys.executable)) != os.path.normcase(new):
        flags = 0x00000008 | 0x00000200 if os.name == "nt" else 0   # detached, new process group
        subprocess.Popen([new], cwd=base, creationflags=flags, close_fds=True)
    sys.exit(0)
'''


def write_legacy_shim(app_dir):
    """Older installs run their old .exe once after the big update; point it at the new one."""
    shim = os.path.join(app_dir, "poe2stasher")
    if os.path.exists(shim):
        shutil.rmtree(shim)
    os.makedirs(shim)
    open(os.path.join(shim, "__init__.py"), "w").close()
    open(os.path.join(shim, "app.py"), "w").write(LEGACY_SHIM)


def main():
    version, launcher = read_version()
    print(f"Building Stashkeeper {version} (launcher {launcher})")
    icon = os.path.join(HERE, "assets", "chest.ico")
    if not os.path.exists(icon):
        sys.path.insert(0, HERE)
        from exilesledger.branding import write_ico
        os.makedirs(os.path.dirname(icon), exist_ok=True)
        write_ico(icon)

    cmd = [sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--windowed",
           "--name", "Stashkeeper", "--icon", icon, "--exclude-module", "exilesledger",
           "--distpath", os.path.join(HERE, "dist"), "--workpath", os.path.join(HERE, "build"),
           "--specpath", os.path.join(HERE, "build")]
    for m in imports_used_by_app():
        cmd += ["--hidden-import", m]
    cmd.append(os.path.join(HERE, "main.py"))
    subprocess.check_call(cmd)

    # The app code lives next to the .exe so updates can replace it.
    app_code = os.path.join(DIST, "app", "exilesledger")
    if os.path.exists(app_code):
        shutil.rmtree(app_code)
    shutil.copytree(PKG, app_code, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    shutil.copy(os.path.join(HERE, "README.md"), DIST)
    write_legacy_shim(os.path.join(DIST, "app"))

    # Release files
    if os.path.exists(REL):
        shutil.rmtree(REL)
    os.makedirs(REL)
    full_zip = os.path.join(REL, "Stashkeeper-windows.zip")
    with zipfile.ZipFile(full_zip, "w", zipfile.ZIP_DEFLATED) as z:
        for root, _, files in os.walk(DIST):
            for f in files:
                full = os.path.join(root, f)
                rel = os.path.relpath(full, os.path.dirname(DIST))
                if rel.split(os.sep)[1:2] == ["data"]:
                    continue        # never ship anyone's settings
                z.write(full, rel)
    # Versions before the rename look for the full update under its old name.
    shutil.copyfile(full_zip, os.path.join(REL, "ExilesLedger-windows.zip"))
    code_zip = os.path.join(REL, "exilesledger-code.zip")
    with zipfile.ZipFile(code_zip, "w", zipfile.ZIP_DEFLATED) as z:
        for root, _, files in os.walk(app_code):
            for f in files:
                full = os.path.join(root, f)
                z.write(full, os.path.relpath(full, os.path.dirname(app_code)))
    json.dump({"version": version, "launcher": launcher},
              open(os.path.join(REL, "update.json"), "w"))

    # Keep your own settings when building on your PC.
    mine = os.path.join(HERE, "data")
    if os.path.isdir(mine) and not os.path.exists(os.path.join(DIST, "data")):
        shutil.copytree(mine, os.path.join(DIST, "data"))
    print(f"\nDone. Your app: {DIST}")


if __name__ == "__main__":
    main()
