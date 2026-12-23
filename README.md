<p align="center"><img src="docs/chest.png" width="96" alt=""></p>

<h1 align="center">Stashkeeper</h1>

<p align="center"><i>for Path of Exile 2</i> · <sub>formerly Exile's Ledger</sub></p>

<p align="center"><b>See what everything in your Path of Exile 2 stash is worth, right on top of the game.</b></p>

<p align="center">
  <a href="https://github.com/ciutyuk-hash/Stashkeeper/releases/latest/download/Stashkeeper-windows.zip"><b>⬇ Download Stashkeeper for Windows</b></a>
  <br><sub><a href="https://github.com/ciutyuk-hash/Stashkeeper/releases/latest">release notes</a></sub>
</p>

> [!WARNING]
> **Beta – still in testing.** Things may not work yet on every setup. If something goes wrong,
> please [open an issue](https://github.com/ciutyuk-hash/Stashkeeper/issues) and attach
> `data\exilesledger.log`.

---

Stashkeeper is a small Windows app that puts a price tag on the items in your stash
while you play. Open a stash tab, and each item it recognises gets its current
[poe.ninja](https://poe.ninja/poe2/economy) price in its corner: in Exalted Orbs, or in
Divine Orbs (gold) when it's worth a Divine or more.

Path of Exile 2 has no stash API, so Stashkeeper works the way you do: it **looks at the
screen** and recognises items by their icons. It never touches the game itself: no
clicking, no key presses, no reading the game's memory, no logging in to your account.

![Price tags on an Abyss stash tab](docs/overlay-abyss-glow.png)

## Features

- **Prices on your stash tabs.** Currency, fragments, essences, omens, abyssal bones, runes,
  soul cores, idols, uncut gems, catalysts, liquid emotions and uniques
  ([which tabs](#which-tabs-it-reads)).
- **Whole stacks, not single items.** The app reads each stack's size, so every label shows what the
  whole stack is worth, with a small divine or exalted picture. A gold glow round the slot marks stacks
  worth more than your limit (1 divine to start with).
- **Whole-stash value.** A box beside the stash adds up every tab you've opened: the total, each
  tab's value and your biggest stacks. It is saved, so it builds up over time, and opening a tab
  again updates it rather than counting it twice. Drag the box anywhere; it stays where you put it. Take items out or put
  them in and the total updates as soon as your mouse leaves the stash.

  ![Stack values and the whole-stash box](docs/overlay-currency-glow.png)
- **Knows the special tabs slot by slot.** Currency, Essences, Fragments, Runes (all five sub-tabs),
  Abyss, Breach, Delirium and Verisium tabs have a fixed place for every item. The app recognises these tabs
  and checks each slot, so every item you have there gets its price in the right place, and empty
  slots (the faded pictures) never do.
- **Fast tab switching.** Old prices disappear the moment you change tab, and a small notice
  says *Checking prices…* and then *Prices ready*. Tabs you've already opened show their
  prices instantly.
- **One hotkey.** Press **F7** in game to turn the overlay on or off.
- **Always current.** Prices refresh every hour. They come from [poe.ninja](https://poe.ninja/poe2/economy),
  copied hourly into this project's [price data](https://github.com/ciutyuk-hash/Stashkeeper/releases/tag/prices)
  so poe.ninja gets one request an hour no matter how many people use the app.
- **Updates itself.** New versions download and install automatically, and never while
  you're in the middle of playing.
- **Light and private.** Everything runs on your PC. No account, no login, nothing about you
  is sent anywhere. The app only downloads prices and updates from this GitHub page and item
  pictures from poe.ninja.

## Which tabs it reads

| Tab | How it's read | What gets a price |
|---|---|---|
| **Currency** | Known slot by slot | Every currency item, shard and tier (plain, Greater, Perfect) |
| **Essences** | Known slot by slot | Lesser, normal, Greater and Perfect essences, plus the special ones |
| **Fragments** | Known slot by slot | Fates, invitations, splinters and other fragments |
| **Runes** (all 5 sub-tabs) | Known slot by slot | Runes, talismans, soul cores and idols |
| **Abyss** | Known slot by slot | Abyssal bones and abyss omens |
| **Breach** | Known slot by slot | Breach splinters and catalysts |
| **Delirium** | Known slot by slot | Liquid emotions |
| **Verisium** | Known slot by slot | Verisium, alloys and crests |
| **Any other tab** (normal, premium, quad, fragments…) | **Off by default.** Searched for item pictures only if you untick *Only price the special tabs* | Currency, fragments, essences, omens, runes, soul cores, idols, uncut gems, catalysts, liquid emotions, abyssal bones and uniques |

*Known slot by slot* means the app recognises the tab's fixed layout and checks each slot, so every
item you have gets its price in its own slot and empty slots (the faded pictures) never do.

> **Heads-up:** outside the special tabs, the app can only guess from item pictures. Look-alike items
> (Vaal and normal versions, tiers, similar soul cores) can get mixed up, so prices on other tabs may be
> wrong. That's why it only prices the special tabs unless you turn that off in settings.

**Not priced:** tablets (the tablet tab is skipped), waystones, and rare or magic gear (their price depends on the mods).
The same list is in the app under ⚙ → *Tabs it reads*.

| Main window | Settings |
|---|---|
| ![Main window with the activity log](docs/app-window.png) | ![Settings window](docs/settings.png) |

## Install

1. Download **[Stashkeeper-windows.zip](https://github.com/ciutyuk-hash/Stashkeeper/releases/latest/download/Stashkeeper-windows.zip)**.
   (On the releases page, don't pick "Source code": that's the program code for developers and
   has no .exe.)
2. Unzip it anywhere, for example `C:\Games\Stashkeeper`.
3. Double-click **`Stashkeeper.exe`**.

The first time, Windows may show *"Windows protected your PC"* because the app isn't
signed. Click **More info → Run anyway**.

On first start the app downloads the prices and about 1,100 item pictures. That takes a
minute or two, and the activity log shows the progress.

## Set up (once, about a minute)

The app needs to know where your stash is on the screen and how big the icons are.

1. **Use Windowed Fullscreen.** In PoE2 go to *Options → Graphics → Display Mode* and choose
   **Windowed Fullscreen** (or Windowed). The overlay can't draw over exclusive Fullscreen.
2. **Open your stash** on a tab with several different items in it. The **Currency** tab
   works best.
3. In Stashkeeper, click **⚙** (top right) → **Set up stash area…** → **OK**.
4. The app hides for 3 seconds: **switch back to the game**.
5. A dark layer appears over the screen. **Drag a box around the stash slots** (just the
   item area, not the tab names above it).
6. The app works out the icon size (a few seconds up to a minute) and says how many items
   it recognised. Done.

Check it worked with **Show sample tags** (fake tags appear over your stash for 6 seconds)
or **Test scan…** (shows exactly what the app saw and recognised).

Works at any resolution, from 1280x720 to 4K. The app measures your stash tab's exact size
itself the first time it sees a special tab. Stack numbers are never guessed: a count it
can't read for certain is left at 1, so a value can be too low but never too high. Counts read
best at 1920x1080 and up.

Redo the set up if you change your resolution, UI scale or move to another monitor.

## Use

- Press **F7** in game (or the **⏻** button) to turn the overlay on or off. The app
  remembers this for next time.
- Open your stash. The tags appear within a second or two.
- The status line in the app tells you what it's doing:
  - 🟢 **Watching your stash**: all good
  - 🟡 **Waiting for PoE2 window**: the overlay only works while the game is the active window
  - ⚪ **Overlay off**: press F7 in game

**Reading the tags:** each tag is the price of **one** item (one orb, one essence), not the
whole stack. **Gold** tags are worth a Divine Orb or more. Items poe.ninja doesn't price
(rares, waystones, most bases) get no tag.

### Settings (⚙)

| Setting | What it does |
|---|---|
| League | Which league's prices to use. Pick the one you play in. |
| Hide items worth less than | Hides tags on cheap items, e.g. `1` hides everything under 1 ex. |
| Match strictness | Move it **up** if you get wrong tags, **down** if items are missed. |
| Only while the PoE2 window is active | Hides the overlay when you alt-tab away. |

## Troubleshooting

| Problem | Fix |
|---|---|
| No tags at all | Make sure the game is in **Windowed Fullscreen**, the status line says *Watching your stash*, and **Show sample tags** works. |
| Set up says it recognised 0–2 items | Open the **Currency** tab with several different orbs and try again; drag the box over the slots only. |
| Some items have wrong prices | Raise **Match strictness** a little. |
| Some items have no tag | poe.ninja may not price them, or lower **Match strictness** a little. |
| F7 does nothing | Another program uses F7. Use the ⏻ button instead. |
| Anything else | Send the file `data\exilesledger.log` with your report in [Issues](https://github.com/ciutyuk-hash/Stashkeeper/issues). |

## Is it safe for my account?

Stashkeeper only takes screenshots of the stash area and draws on top of the screen, like
other overlays. It does **not** click, press keys, automate anything, read or change the
game's memory or files, or connect to Grinding Gear Games' servers.

That said, Grinding Gear Games doesn't approve or certify any third-party tools, and its
policies can change, so like every PoE tool, **use it at your own risk**.

## Updates

Every time you start the app it checks this page for a new version, and if there is one it
installs it straight away (the app restarts once, within a few seconds). While it's running it
checks again every 6 hours and installs then only when you're not in the game.
*⚙ → Check now* checks straight away.

Don't want automatic updates? Untick *Install updates automatically* in ⚙. The app then only tells
you when a new version is out, and installs it when you click *Check now*.

## For developers

```text
run.bat          run from source (installs numpy, opencv, mss on first run)
build_exe.bat    build Stashkeeper.exe into dist\Stashkeeper
python -m unittest discover tests
```

**Price data:** `.github/workflows/prices.yml` runs `tools/mirror_prices.py` every hour and
uploads one small file per league to the `prices` release. If that copy is more than 3 hours
old, the app asks poe.ninja directly instead.

**Releasing:** bump `VERSION` in `exilesledger/version.py` (and `LAUNCHER` if `main.py` or
the libraries changed) and push to `main`. GitHub Actions builds the .exe and publishes the
release; every running copy picks it up.

## Credits

Prices and item pictures come from [poe.ninja](https://poe.ninja). Thank you!

Stashkeeper isn't affiliated with or endorsed by Grinding Gear Games in any way.
Path of Exile is a trademark of Grinding Gear Games.
