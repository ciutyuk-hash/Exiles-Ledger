# PoE2 Stasher - stash price overlay

Shows the poe.ninja price of each item in your Path of Exile 2 stash, right on top of
the game. PoE2 has no stash API, so the app recognises items on screen by their icons.

## Start it
Double-click `PoE2Stasher.exe` (in the release zip, or build it yourself with
`build_exe.bat`). To run from the source code instead, double-click `run.bat`. It needs Python 3.10 or newer from python.org. The first time,
it installs three packages (numpy, opencv, mss) and downloads item icons from poe.ninja.

## Set up (once)
1. Play in Windowed Fullscreen (the overlay can't draw over exclusive Fullscreen).
2. Open your stash, click "Set up stash area…", switch to the game and drag a box around
   the stash slots. Redo this if you change resolution or UI scale.

## Use
Press F7 in game to turn the overlay on or off. It remembers this and turns itself on
next time once prices are loaded.

- A small notice above your stash says "Checking prices…" while it looks at a tab and
  "Prices ready · N items" when the tags are up. When you switch tabs the old tags
  disappear straight away.
- Each tag is the price of ONE item (one orb, one essence…), in ex, or in div (gold) when
  it's worth a Divine or more.
- Tabs you've already looked at show their prices instantly when you come back to them.
- Prices refresh from poe.ninja every hour.

"Test scan…" shows exactly what the app saw and recognised. If you get wrong tags, move
"Match strictness" up; if it misses items, move it down.

## Updates
The app checks GitHub for a new version when it starts and every 6 hours. It downloads
updates by itself and restarts to install them when you're not in the game. The activity
log shows each step; ⚙ settings has a "Check now" button.

## Making a release (for the developer)
1. Bump `VERSION` in `poe2stasher/version.py` (and `LAUNCHER` if `main.py` or the
   libraries changed, so users get the full download).
2. Push a tag such as `v2.1.0`. GitHub Actions builds `PoE2Stasher.exe` and publishes
   the release; every running copy picks it up.

## Safe for your account
The app only looks at the screen. It never clicks, presses keys or reads game memory.

## Files
`data\` holds your settings (`stasher.db`), cached prices, item icons and a log
(`stasher.log`) that helps track down problems.
