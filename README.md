<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/retroreversing-logo-dark.png">
    <img alt="decompdecomp: RetroReversing Edition" src="docs/retroreversing-logo-light.png" width="720">
  </picture>
</p>

<p align="center">
  <a href="LICENSE"><img alt="AGPL-3.0 license" src="https://img.shields.io/badge/license-AGPL--3.0-157a49?style=flat-square"></a>
  <img alt="Linux" src="https://img.shields.io/badge/platform-Linux-15140f?style=flat-square">
  <img alt="macOS" src="https://img.shields.io/badge/platform-macOS%20Intel%20%2F%20Apple%20Silicon-15140f?style=flat-square">
  <img alt="Windows" src="https://img.shields.io/badge/platform-Windows%2010%20%2F%2011-15140f?style=flat-square">
  <a href="https://discord.gg/hhEm3zZagB"><img alt="Discord" src="https://img.shields.io/badge/Discord-join-5865F2?style=flat-square&logo=discord&logoColor=white"></a>
</p>

**decompdecomp** decompiles games you own. AI agents write C or C++ for each function, the game's original
compiler builds it, and when the result is the same as the game, byte for byte, the function is matched. In the end
you get a project that builds your game again, exactly.

This is the **RetroReversing edition**, a fork of [n-delic/decompdecomp](https://github.com/n-delic/decompdecomp)
that adds project import, ROM handling, cheaper matching, collaboration and a lot of speed. Everything upstream does,
it does too. Report issues at [RetroReversing/decompdecomp](https://github.com/RetroReversing/decompdecomp/issues).

<p align="center">
  <img alt="decompdecomp on Demo Quest 64: the autopilot matches functions for free, then a helper matches more, each judged byte for byte." src=".github/assets/demo.webp" width="900">
</p>

> Every feature below is described in detail in **[docs/FEATURES.md](docs/FEATURES.md)**.

## What this edition adds

### Matching for less (fewer paid tokens)

- **Automatic repairs before paid agents** – local repair families (the [decomp-repair](https://github.com/RetroReversing/decomp-repair)
  library, Rust-backed) fix casts, signedness, literals, ordering and switch shapes from the byte difference.
- **Free attempts from similar code** – verified C from your other games, tiny-function templates, library C and
  reuse by function name, each judged on the destination's exact bytes.
- **Deep Permuter** with budgets, target-guided local repairs, near-miss investigation and exportable metrics.
- **Repair rules** agents can write as JSON and that prove themselves before they are kept.
- **C lines behind assembly differences**, recent-match follow-ups and library leads in every brief.
- **Rust judge and gateway** – N64 attempts, diffs and rebuild checks use a native judge; a Rust MCP gateway
  answers agents within a deadline.

### Agents

- More helpers: Claude Code, Codex, Cursor Agent, Kimi Code, opencode, Antigravity, ZCode / ZCode CLI, Oh My Pi, WorkBuddy (CodeBuddy Code),
  and any OpenAI- or Anthropic-compatible API.
- **Multiple Claude accounts**, per-agent work choice (by recency or model history), editable prompts and tool policy.
- **Resuming interrupted agents**, continuation with repair evidence, shared knowledge across sessions.
- **Polishing for porting** – a configurable checklist (names, camelCase, 64-bit PC builds); a Polished/Unpolished
  toggle in the editor.

### Projects and games

- **Import existing decomp projects**, with their own `.venv`, automatic references from the original image, and
  **autopilot on imported projects**.
- **Independently linked code images** – compressed code and overlays tracked as objdiff units.
- **Explore the rest of a ROM**, RNC-packed N64 programs, a **ROM library** of your games.
- **Rebuildable repository saves** – a full, byte-verified decomp repo with progress in `progress/`, automatic commits
  and queued pushes.
- **Share code between local projects** and keep matches when closing a project.
- **Linux-only compilers on macOS** through an optional sandboxed Linux runner.

### Working together

- **Invite browser contributors** and **sign in with GitHub**; hosted rooms that survive app restarts.
- **Local browser workers**, an installable phone app with offline saved views.
- **Run without a desktop window** (headless server mode).

### Speed and reliability

- Responsive with many projects: cached read paths, incremental live views, history and map refreshes,
  background verification that never blocks the UI, stuck-compiler detection, compiler memory limits on macOS.
- Separate data folder (`~/Decomp-RetroReversing`) so it runs **alongside upstream** without touching it.
- Choose which fork the app updates from.

## Platforms

| Platform | Status |
| :-- | :-- |
| Nintendo 64 | Recommended |
| PlayStation, PlayStation 2, PSP | Beta |
| PlayStation 3 / 4 | Beta (your decrypted ELF; PS4 needs the Linux app) |
| GameCube, Wii, Nintendo DS, Game Boy Advance | Beta |
| Windows PC games, Original Xbox, Xbox 360 | Beta (Xbox 360: your own XDK) |
| 3DS, Switch | Community decomps only |

Which feature works where: [ROADMAP.md](ROADMAP.md).

## Decomp projects made with it

Games being decompiled with this edition. Bring your own copy of the game to build them.

| Game | Console | Repository |
| :-- | :-- | :-- |
| 007: The World Is Not Enough | N64 | [twine-n64-decomp](https://github.com/RetroReversing/twine-n64-decomp) |
| V-Rally Edition 99 | N64 | [v-rally-decomp](https://github.com/RetroReversing/v-rally-decomp) |
| Turok: Dinosaur Hunter | N64 | [turok-decomp](https://github.com/RetroReversing/turok-decomp) |
| South Park | N64 | [south-park-decomp](https://github.com/RetroReversing/south-park-decomp) |
| Micro Machines 64 Turbo | N64 | [micromachines64turbo-n64-decomp](https://github.com/RetroReversing/micromachines64turbo-n64-decomp) |
| Blues Brothers 2000 | N64 | [blues-brothers-2000-decomp](https://github.com/RetroReversing/blues-brothers-2000-decomp) |
| Penny Racers | N64 | [penny-racers-decomp](https://github.com/RetroReversing/penny-racers-decomp) |
| The New Tetris | N64 | [new-tetris-n64-decomp](https://github.com/RetroReversing/new-tetris-n64-decomp) |
| Rugrats in Paris | N64 | [rugrats-in-paris-n64-decomp](https://github.com/RetroReversing/rugrats-in-paris-n64-decomp) |
| Aero Fighters Assault | N64 | [aero-fighters-assault-decomp](https://github.com/RetroReversing/aero-fighters-assault-decomp) |
| Asteroids Hyper 64 | N64 | [asteroids-hyper-64-decomp](https://github.com/RetroReversing/asteroids-hyper-64-decomp) |
| Brunswick Circuit Pro Bowling | N64 | [brunswickbowling-n64-decomp](https://github.com/RetroReversing/brunswickbowling-n64-decomp) |
| Shadow Man | N64 | [shadowman-decomp](https://github.com/RetroReversing/shadowman-decomp) |
| Jackie Chan Adventures | GBA | [jackie-chan-gba-decomp](https://github.com/RetroReversing/jackie-chan-gba-decomp) |

Using decompdecomp for your own decomp? [Open an issue](https://github.com/RetroReversing/decompdecomp/issues) to have it listed.

## Install

**Linux** (also fetches the free compilers and keeps itself updated):

```bash
curl -fsSL https://raw.githubusercontent.com/RetroReversing/decompdecomp/main/site/public/install.sh | bash -s -- --source branch:main
```

`.deb`, `.rpm` and AppImage packages are on the [releases page](https://github.com/RetroReversing/decompdecomp/releases).

**macOS** (12+, Intel or Apple Silicon): download `macos_arm64` or `macos_x86_64` from the
[releases](https://github.com/RetroReversing/decompdecomp/releases) and move `decompdecomp.app` to Applications
(it isn't notarized yet: approve its first launch in Privacy & Security). Or install from source:

```bash
git clone --branch main https://github.com/RetroReversing/decompdecomp.git && cd decompdecomp && bash site/public/install.sh
```

**Windows** 10/11: download the portable `windows-x64` zip from the
[releases](https://github.com/RetroReversing/decompdecomp/releases) and open `decompdecomp.exe`.
PS1, PS2 and most N64 games need **WSL 2** (`wsl --install`).

Full install notes, including source installs and moving to another computer: [docs/FEATURES.md](docs/FEATURES.md#install).

## Start

1. **Open a game** you own (or Demo Quest 64). The app offers that console's compilers and finds which one built it.
2. **Start agents** – any API model or a CLI helper. Run several: they work on different functions.
3. **Watch the map.** Each square is a function and turns green when it matches. The autopilot does the easy ones free.
4. **Export** a project that builds your game again, byte for byte.

## Run the Deep Permuter overnight

The Deep Permuter searches C rewrites of near-miss functions until they match, which takes a lot of CPU. You can
have it run while you sleep, on one project after another. It runs inside the app, so the app must be running (with
or without a window), and the `decomp deep-pass` command drives it (`uv run decomp ...` from a source checkout):

```bash
decomp deep-pass start --random --rotate --until 10:00 --next-after 30 --skip-working
```

- `--random --rotate` picks a project that has open functions, and gives every project a turn before any project
  gets a second one (across nights; the list is `.decomp/deep-pass-rotation.json` in your data home).
- `--until 10:00` waits, then stops the pass at that time. Verified improvements are saved as they are found.
- `--next-after 30` moves to another project once the pass has gone 30 minutes without progress.
- `--skip-working` leaves alone projects your agents are working on.
- `decomp deep-pass status` shows how it's going; `decomp deep-pass stop` stops it.

`tools/decomp-nightly-deep-pass.sh` wraps this for a scheduler, from a source checkout with [uv](https://docs.astral.sh/uv/). If the app is already running it uses it (and leaves
it running); otherwise it starts the app with no window and with compiler scratch on a RAM disk
(`tools/decomp-ramdisk.sh`), and quits it at the end. It also keeps a Mac awake while it works.

**macOS (launchd).** macOS doesn't let scheduled jobs read `~/Documents`, `~/Desktop` or `~/Downloads`, so give the
job its own checkout somewhere else:

```bash
git clone https://github.com/RetroReversing/decompdecomp.git ~/decompdecomp-nightly && cd ~/decompdecomp-nightly && uv sync
```

Copy `tools/launchd/com.decompdecomp.nightly-deep-pass.plist` to `~/Library/LaunchAgents/`, fill in its placeholders
(the checkout, your home folder and your data home; its comment says how) and load it:

```bash
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.decompdecomp.nightly-deep-pass.plist
```

It starts at 02:00 by default; change `Hour` and `--until` in the file for other hours. To have the Mac wake for it,
schedule a wake a minute before (this needs your password):

```bash
sudo pmset repeat wakeorpoweron MTWRFSU 01:59:00
```

Its log is `.decomp/nightly-deep-pass.log` in your data home. To try it now:
`launchctl kickstart gui/$(id -u)/com.decompdecomp.nightly-deep-pass`; to remove it: `launchctl bootout
gui/$(id -u)/com.decompdecomp.nightly-deep-pass`.

**Autopilot every day.** `tools/decomp-daily-autopilot.sh` does the same for Autopilot over every project
(`tools/autopilot_all.py`, options such as `--parallel 10` passed through): it uses the home's app if it's running,
otherwise starts it headless with compiler scratch in RAM and quits it at the end. A run that finds the last one
still going exits. `tools/launchd/com.decompdecomp.daily-autopilot.plist` runs it at 13:00, installed the same way;
its log is `.decomp/logs/daily-autopilot.log`.

**Linux (cron).** Add a line with `crontab -e`, with the paths of your checkout and data home:

```
0 2 * * * DECOMP_HOME=$HOME/Decomp-RetroReversing $HOME/decompdecomp/tools/decomp-nightly-deep-pass.sh --until 09:00 --skip-working --next-after 30 --rotate >> $HOME/nightly-deep-pass.log 2>&1
```

More: [docs/FEATURES.md](docs/FEATURES.md) ("A scheduled deep pass").

## More

- [The guide](docs/GUIDE.md) · [Full feature reference](docs/FEATURES.md) · [ROADMAP.md](ROADMAP.md) ·
  [CONTRIBUTING.md](CONTRIBUTING.md) · [Discord](https://discord.gg/hhEm3zZagB)

## Use it responsibly

- Use only games that you own. decompdecomp contains no game code and supplies no ROMs.
- Everything runs on your computer; nothing of your game is sent anywhere except to the AI model you choose.
- Don't publish the code it makes from a game: it belongs to the game's rights holder.

## Credits and license

decompdecomp is by NDelic and continues [decomp.wtf](https://github.com/i12bp8/decomp.wtf) by
[Sam Wolfs (@i12bp8)](https://github.com/i12bp8) (not related to or endorsed by decomp.wtf). The RetroReversing
edition is maintained by [RetroReversing](https://github.com/RetroReversing).

Free software under the [GNU AGPL v3](LICENSE) © 2026 NDelic. Code from decomp.wtf is MIT-licensed:
[LICENSE-decomp.wtf](LICENSE-decomp.wtf).

<p align="center"><sub>Not related to Nintendo, Sony or Microsoft. Platform names are trademarks of their owners.</sub></p>
