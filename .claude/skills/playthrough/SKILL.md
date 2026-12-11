---
name: playthrough
description: Create or modify/extend a RAM-verified playthrough for a decompdecomp ROM project (from cold boot or dev boot) while diagnosing and fixing every general port, runtime, overlay, or renderer bug discovered along the way as tested, merged PRs so future games don't hit the same issues. Use for "/playthrough create a new playthrough for PROJECT from beginning to end", "/playthrough extend NAME in PROJECT", or debugging port freezes and rendering glitches reached during gameplay.
---

# Script a playthrough and fix every port bug along the way

In Claude Code, use `/playthrough <request>`. In Codex/Antigravity, use `$playthrough` or `/playthrough <request>`.
For long end-to-end runs, combine with `/goal` (e.g. `/goal /playthrough create a new playthrough for rugrats-in-paris from beginning to end`).

## Never (read first)

- **Never touch, restart, or edit the user's primary app checkout or running app.** Always create a fresh sibling worktree off `origin/main` for every port or app fix (`git worktree add -b fix/<name> ../decompdecomp-rr-<name> origin/main`).
- **Never write game-specific hacks in the port layer.** No title checks, no hardcoded game VRAMs, no game-specific workarounds in `src/decompnet/port/` or `src/decompnet/consoles/*/port_wasm/`. Every port fix must be general so all future games benefit.
- **Never finish with an open unmerged PR.** Test, lint (`uv run ruff check src tests projects`), open a PR, wait for checks (`gh pr checks --watch`), squash-merge (`gh pr merge --squash --delete-branch`), and remove the worktree and local branch before continuing.
- **Read live databases strictly read-only (`?mode=ro`)** — both `<home>/.decomp/decomp.db` and `<home>/.decomp/project-databases/<id>.sqlite3`.
- **Never overwrite the user's own game saves (`game.eep`, `game.sra`, `game.fla`).** Always point `PORT_SAVE`, `PORT_SRAM`, and `PORT_FLASH` at a scratch directory during headless runs.
- **Never guess when the reference emulator can tell you.** Compare against `mupenRE` (N64) before deciding whether a freeze, crash, or visual anomaly is a port bug or original retail ROM behavior.

## The two goals (and their order)

A playthrough run delivers **two things**, and the first always takes priority over the second:

1. **Fix every general port issue you hit — first.** Whenever the port crashes, freezes, hits OOM, mis-renders, drops physics/collisions, or diverges from the reference emulator, stop scripting, isolate the root cause, land a general tested fix as a merged PR, rebuild your scratch port binary, and verify the scene now works cleanly. Do **not** route around a port bug and leave it broken for future games.
2. **Build or extend a real, verified playthrough.** Save cumulative controller inputs, granular milestones (with screenshots), and structured findings in `<project_root>/build/playthrough/` (`script.json` or `runs/<id>.json`) so the user can watch it back with **Porting → Playthrough script → Watch / Replay** and so `playthrough_saves.py` automatically backs it up and commits it to the project's progress repo.

## Step 1: Orient (new vs existing playthrough)

1. **Locate the project** (read-only):
   - Find the active data home (`~/Decomp-RetroReversing-dev` or `~/Decomp-RetroReversing`, or `$DECOMP_HOME`).
   - Query `<home>/.decomp/decomp.db?mode=ro` for the project's `id`, `slug`, and `root`.
   - Read `<home>/.decomp/project-databases/<id>.sqlite3?mode=ro` for the project's `config` (including `rom.file`, `progress_folder`, `auto_commit_folder`) and polished `symbols` (globals with names, addresses, C types, descriptions).
2. **Inspect existing playthroughs**:
   - List `<project_root>/build/playthrough/script.json` and `<project_root>/build/playthrough/runs/*.json`.
   - Check `<project_root>/port/dev-boot.json` to see if an accepted dev boot recipe exists.
   - **Creating a new playthrough**: pick a clean lowercase slug (`^[a-z0-9][a-z0-9_-]{0,63}$`), decide whether it starts from cold boot (`"dev_boot": false`) or dev boot (`"dev_boot": true`, if requested and a recipe exists), and choose `"clock": "vi"` (default 60 Hz retrace clock, matches interactive Play & record) or `"clock": "frames"` (buffer-swap clock).
   - **Modifying / extending an existing playthrough**: read its JSON first (`inputs`, `milestones`, `notes`, `issues`, `clock`, `dev_boot`). Keep verified milestones intact unless intentionally re-branching from an earlier point, and clear any `issues` that you fix along the way.
3. **Prepare a scratch port build**:
   - Build or reuse the project's port binary in a scratch directory (never mutating the app's own build folder while the user is playing).
   - Whenever you merge a port fix PR, recompile the affected host/interp/port objects into your scratch build and verify the fix before continuing.

## Step 2: RAM-guided scripting (don't fly blind)

Blindly guessing button timings wastes time. Use the game's own symbols and decompiled C:

1. **Read polished globals and matched C** from `progress/src/` and the project DB (`symbols` where `polished=1` or matching keywords like `scene`, `level`, `menu`, `state`, `player`, `pos`, `pad`, `button`, `portal`, `warp`, `ticket`, `score`).
2. **Use fast headless RAM probes**:
   - Set `PORT_SAMPLE=1` to skip software RDP rasterization while dumping RAM (`PORT_RAM_DUMPS=vi:path` for `vi` clock, or `PORT_FRAME_DUMPS=swap:path` for `frames` clock).
   - Set `PORT_INPUT_CLOCK=vi` (or `frames`) and `PORT_INPUT=<script>` (comma-separated `<t>:<buttons>`, e.g. `120:START,140:,300:SX=-30+SY=80,360:`; empty RHS releases all).
   - Read exact player `(x, y, z)`, camera `(x, y, z)`, menu cursors, and level/portal trigger tables directly from the RAM dumps to compute exact steering angles and durations.
3. **Verify visuals & capture milestone screenshots**:
   - Run with `PORT_FRAMES=<dir>`, `PORT_FRAME_EVERY=N`, `PORT_FRAME_FROM_VI=M`, and `PORT_FAST_FORWARD_UNTIL=M` (without `PORT_SAMPLE=1`) to inspect rendered frames and catch visual/rendering glitches early.
   - Copy a clean frame for each milestone to `<project_root>/build/playthrough/<id>_milestone_<slug>.png` (or `milestone_<slug>.png` for `default`) and reference its basename in the milestone's `"screenshot"` field.
4. **Use `PORT_DEV_BOOT` for rapid deep-game QA**:
   - Even when building a cold-boot playthrough, you can write a temporary `PORT_DEV_BOOT` script (`W <vi> <addr> <size> <val>` / `R <from> <to>`) in scratch to jump straight into later levels, minigames, or bosses and verify the port handles them cleanly before scripting the full path there.
   - If the user asked for a dev-boot playthrough, set `"dev_boot": true` on the playthrough JSON so both headless runs and **Watch / Replay** apply `port/dev-boot.json` automatically.

## Step 3: Diagnose & fix port issues (the most important part)

Whenever you hit a **freeze, crash, black screen, OOM, broken physics/collision, missing graphics, or wrong behavior**:

1. **Cross-check against the reference emulator first**:
   - For N64: run `mupenRE` (`python -m decompnet.consoles.n64.emulator ROM --vis N ...` or `tools/n64_frame_compare.py`) with the same inputs.
   - If the original ROM behaves identically (e.g. a cut/unwired debug scene or retail softlock), it is **not** a port bug — log a `[state]` or `[qa]` note explaining what the retail ROM does and move on.
   - If the emulator works and the port fails or diverges, **it is a port bug — fix it before moving on.**

2. **Isolate the root cause quickly**:
   - Read the port's `stderr` (`port.log`): look for `interpreter pc: 00000000`, `Out of Memory`, `render: display list`, `fiber`, or `unlisted_entries`.
   - **Overlay / compiled-function binary search**: if a specific scene breaks in compiled C, force half of that scene's compiled functions to run via the MIPS interpreter (`host.c` / `mips.c`) and binary-search down to the single offending function in 3–5 runs.
   - Check the generated C (`funcs.c`, `interp.c`, `calls.json`) and host runtime (`src/decompnet/consoles/<console>/port_wasm/host.c`) for general bug classes:
     - **Cooperative fibers / threads**: stale or recycled fiber state on scene transitions (`host.c`).
     - **ABI / `call_fixes` type mismatches**: swapping float and integer parameter/return types (`port/wasm/build.py`).
     - **Missing host libm / runtime functions**: `sqrtf`, `sinf`, `cosf`, `floorf`, `ceilf`, etc. returning 0 or NaN.
     - **Overlay VRAM sharing & cross-overlay calls**:
       - Imports sharing a VRAM with exported overlays missing interpreter bridges (`port/wasm/interp.py`).
       - `port_func_as()` stopping at the first overlay entry instead of scanning all entries sharing a VRAM (`host.c`).
       - Direct C calls crossing overlapping overlay segments (`vram - rom_offset`) instead of routing through runtime VRAM bridges (`guard_cross_overlay_calls` in `port/wasm/build.py`).
     - **DMA / RDP / RSP / audio / controller / save-type quirks**: check `host.c` and `consoles/<console>/port_wasm/`.

3. **Land the fix as a general, tested PR**:
   - Create a fresh sibling worktree from `origin/main`:
     ```bash
     git fetch origin main
     git worktree add -b fix/<short-name> ../decompdecomp-rr-<short-name> origin/main
     ```
   - Implement the general fix in `src/decompnet/...` (no game-specific logic).
   - Add a focused regression test in `tests/` (e.g. `tests/test_n64_port_host.py`, `tests/test_n64_port_interp.py`, `tests/test_playthrough_agents.py`).
   - Run tests and linter in the worktree's own environment:
     ```bash
     DECOMP_BUILD_GATEWAY=0 uv sync
     uv run pytest <relevant tests> -q
     uv run ruff check src tests projects
     ```
   - Recompile your scratch port binary with the fix and verify the game scene now renders and plays cleanly!
   - Commit, push, open a PR with `gh pr create`, wait for checks (`gh pr checks --watch`), merge with `gh pr merge --squash --delete-branch`, and remove the worktree + local branch (`git worktree remove --force ... && git branch -D ...`).

## Step 4: Save, verify, and keep the playthrough clean

Keep `<project_root>/build/playthrough/<script.json or runs/<id>.json>` continuously updated as you progress so the user always has a live backup they can inspect and replay:

```json
{
  "id": "my-playthrough",
  "name": "My Playthrough",
  "inputs": "120:START,140:,...",
  "target": "port",
  "clock": "vi",
  "dev_boot": false,
  "milestones": [
    {
      "name": "short-milestone-slug",
      "vi": 4700,
      "checks": [],
      "note": "What happened and what was verified.",
      "screenshot": "my-playthrough_milestone_hub.png",
      "final": false
    }
  ],
  "notes": [
    "[timing] ...",
    "[state] ...",
    "[navigation] ...",
    "[port] PR #XXXX fixed ...",
    "[qa] ..."
  ],
  "issues": [],
  "complete": false,
  "dead_end": false
}
```

- **Granular milestones**: checkpoint every distinct screen, hub, minigame, level, objective, boss, and ending with a verified screenshot.
- **Keep `inputs` faithful**: every milestone's screenshot and state must match what `inputs` actually reaches.
- **Clear resolved `issues`**: once a port issue is fixed and merged, remove it from `issues` and record the PR in `notes` (`[port] ...`).
- **Auto-backup & auto-commit**: `playthrough_saves.py` automatically mirrors `build/playthrough/` into `progress/playthrough/` and commits changes when the project is open with auto-commit enabled.
- **Set `"complete": true`** (and `"final": true` on the final milestone) only when the requested playthrough goal is fully reached.

## Reporting back

Summarize concisely:
1. **Port fixes merged** (PR numbers, root causes, and why they help all games).
2. **Playthrough progress** (name/id, path, milestone count, clock/dev_boot mode, and how to watch it back via **Porting → Playthrough script → Watch / Replay**).
3. **Any remaining blockers or retail ROM quirks** confirmed against the reference emulator.
