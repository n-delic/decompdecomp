---
name: fix-unknown-bytes
description: Investigate the unknown bytes in a ROM project's ROM Explorer map and fix how the app finds them, in the asset library (RetroReversing/decomp-assets) or the app, each fix released, pinned and merged with a test. Use for "fix the unknown bytes in PROJECT", "what are the unknown bytes in PROJECT", "detect the rest of PROJECT's assets".
---

# Fix a project's unknown bytes

The user names a project. Find out what its unknown bytes really are, teach the recognisers to find them in every
game made the same way, and show the number going down. The aim is detection in the app, not labels on one game:
never add a rule that only fits this game's offsets.

## Never

- Never touch the user's running app, its data home or its projects (AGENTS.md, "Never disturb"). Read the live
  databases only through the script, which copies them with `?mode=ro`. Never restart the app.
- Never commit or publish game data: no ROM bytes in tests, commits, PRs or issues. Tests build synthetic bytes in the
  format; a dump in your own reasoning is fine.
- Never name the game in code, tests, commits or PRs: "a packed N64 shooter", "a 9 MB N64 game".
- Never call something `validated` unless its structure or checksums prove it. Use `tentative` for what is only likely.
  A wrong validated asset is worse than an unknown byte.

## 1. Find the project

Find the app the user means (AGENTS.md, "find the running app on this machine"): its `DECOMP_HOME` is the `--home` to
use. A project lives in `<home>/.decomp/decomp.db` (`projects`: slug, root) and its own
`<home>/.decomp/project-databases/<id>.sqlite3`, which holds its config: segments, functions and symbols. ROM mode
only: forked (PROJECT mode) decomps have no ROM Explorer map.

## 2. List what is unknown

Make a worktree from `origin/main` for the app and a scratch environment (AGENTS.md):

    git worktree add -b fix/<short-name> ../decompdecomp-rr-<short-name> origin/main
    UV_PROJECT_ENVIRONMENT=$SCRATCH/venv DECOMP_BUILD_GATEWAY=0 uv sync    (in that worktree)
    $SCRATCH/venv/bin/python .claude/skills/fix-unknown-bytes/scripts/unknown_bytes.py PROJECT --home HOME --work $SCRATCH/ub

It runs what the scan worker runs (the recognisers, then `rom/explorer.analyse`) on read-only copies. It prints the
totals, the unknown regions grouped by their neighbours and size, and the largest ones with their first bytes.
`--at 0xOFFSET` shows every region at an offset with all its evidence, and `--rescan` scans again after a change.
A scan takes 30–90 s, and the report is cached in `--work`.

Write down the starting number: unknown bytes and regions.

## 3. Work out what each group is

Start with the groups. Hundreds of identical tails are one cause, and one large region is usually another. For each:

- **Look at the neighbours.** A tail of a few bytes after every asset of one kind means that recogniser stops short.
  For example, an RNC chunk's zero padding plus `END!` after each lone compressed stream.
- **Read the words.** Common patterns:
  - A first word that equals the region's size is a self-sized table. Rows of offsets that land exactly on the
    following assets make it a file directory; check them with the next assets' starts.
  - Rising offsets with a constant base are a pointer table.
  - ASCII is strings. `0x8xxxxxxx` words are RAM pointers. Floats show as `0x3f…`/`0x42…`.
- **Check the segments.** Is the region inside a segment, between two segments at one ROM-to-RAM offset, or past a
  segment's end where the code still references it? Bytes the code references are the program's data. Check the
  project's segments and what the functions' relocs point at.
- **Check for code.** Decode it (capstone, `arch.get(id).capstone`). Code with no function is a split problem, not an
  asset; the explorer only labels it tentatively. To add it to the project, the user's **Split** with the address
  after the previous function's end (`split_rom_by_you`, `Console.function_at`) or **Add missed functions**.
- **Check the emulator** where it helps (N64: AGENTS.md, "A reference for what the console does") to see which code
  reads a region.

Confirm a theory against every instance in the game before writing code: write a throwaway script in your scratchpad
that checks each table row, each checksum and each extent. Recognisers that check structure (sizes, sums, offsets
landing on known starts) are the ones worth keeping.

## 4. Fix it where it belongs

- **A format** (a container, a directory, a stream's extent, a texture, sound or model): the asset library
  RetroReversing/decomp-assets (`decompassets`, AGPL, no `decompnet` imports; AGENTS.md "asset recognisers"). N64
  recognisers are `src/decompassets/n64/<module>.py`, gathered in `n64/__init__.py` `regions()` and previewed in
  `preview()`. Look first for a module that already parses the format or a relative of it: `rg` the magic, the
  layout name, the codec. Extend it rather than adding a near-copy.
  1. Make a worktree from its `origin/main` on a `feat/`/`fix/` branch.
  2. Install it into the scratch venv to iterate: `uv pip install --python $SCRATCH/venv/bin/python -e <worktree>`.
  3. Add a test with synthetic bytes under its `tests/`, including the cases that must be refused. Its whole suite
     takes seconds: run it (`uv run pytest -q tests`), and `uv run ruff check src tests`.
  4. Open a PR, wait for its check, and merge with `gh pr merge --squash --delete-branch`.
  5. Tag the next version on the merge commit (`git tag --sort=-v:refname | head -1`, then `vX.Y+1.0`) and push the tag.
- **Mapping, segments, explorer rules** (what is mapped, data vs. unknown, loose code): the app's
  `src/decompnet/rom/explorer.py`, shared by every ROM console, so write the rule for all of them.
  Console-specific detection goes under `consoles/<id>/` (N64 RSP microcode: `consoles/n64/rsp_prefix.py`, added
  in `consoles/n64/__init__.py` `asset_regions`). A new region kind also needs `KINDS` in
  `app/rom_explorer.py` and `ROM_TYPES`/colours in `app/static/js/rom-explorer.js` (the GUI test checks the colours
  are distinct).
- **Bump the library in the app's PR:** change the tag in `pyproject.toml` (`decompassets @ …/vX.Y.Z.tar.gz`), run
  `uv lock`, then `uv sync` the scratch venv so it runs the released library rather than your editable copy.

A saved map goes stale when the worker, `rom/explorer.py` or the library version changes (`app/rom_explorer.py`
`_scanners`). A change in any of them rescans the user's map when they open it after restarting.

## 5. Prove it

- Rerun the script with `--rescan` and record the unknown bytes and regions before and after, plus the scan time.
  A recogniser that adds more than a few seconds needs a cheaper check, for example reading headers instead of
  decoding everything. Then check with `--at` that each former region has the kind you meant, and that nothing
  validated took bytes it shouldn't.
- Run the related app tests, not the whole suite: `tests/test_rom_explorer.py`, `test_decompassets.py`,
  `test_rom_assets.py`, `test_asset_inspection.py`, the console's tests (`test_consoles.py -k n64`), and
  `test_gui.py -k rom` for GUI changes. Some of these fail on `main` already: run any failure on a clean
  `origin/main` worktree before calling it yours, and list both kinds in the PR.
- `uv run ruff check src tests projects`.

## 6. Land it and report

Open the app PR, describing the game by kind, the numbers before and after, what each group was, and the tests.
Merge it (`gh pr merge --squash --delete-branch`), remove the worktrees and fast-forward the primary checkout's `main`
(AGENTS.md). Tell the user:
- what each group of unknown bytes was;
- the before and after numbers;
- the PRs and the library version;
- what is left and why;
- that their app needs `uv sync` and a restart (its Restart button) before the map rescans.
If code with no function turned up, offer to add it with Split; that changes their project, so ask first.
