# A native objdiff judge for project-mode (fork) functions

The Rust `decomp-mcp-gateway deep-permute` child judged only ROM-mode functions natively (compile, link at the function's real
address, compare bytes: `gateway/src/deep_judge.rs`). A PROJECT-mode function (a fork of a public decomp, or a GameCube, Wii, DS or
PC project the app made) was refused by `rust_permuter._eligible` and searched by the Python search. This is the design of the
judge that lets the child take such functions, and what it does and does not cover.

## What the Python judge does for a fork function

`Search._score` -> `ForkEngine.attempt` (`app/forkengine.py`, `_attempt`):

1. The candidate definition is written INTO the unit's source file in the project tree (`_place`), under the tree's lock (shared;
   exclusive for a unit linked into the game) and the unit's lock.
2. The project's own build builds the unit's object (`_build_unit`: `ninja <object>` or `make`); builds of one project take turns.
3. `objdiff-cli diff -o - --format json -c <options> [-p <project> -u <unit>] <symbol>` compares the object with the target
   (`forks/objdiff.py`, `ForkProject.diff`). Options are the progress report's (`objdiff.REPORT_OPTIONS`) plus the project's and unit's.
4. The score is `scaled(match %, n_insns)` = `0` if 100 else `max(1, round((1 - pct/100) * n_insns * 100))`; a function the object does
   not define scores as `n_insns * 100`; a function whose instructions all match but whose loaded constants differ scores
   `max(1, number of differing literals)` (`forks/literals.py`).
5. Every other function of the unit that matched before the try (`protected`) must still match: if one does not, the try is REJECTED
   (no score). A unit linked into the game must also keep the whole image verified.
6. The file is put back (`undo`), the unit rebuilt, and the attempt recorded.

So the Python judge is serial per project (one tree, one build at a time), and its per-candidate cost is a build plus an
objdiff process, not Python bytecode: the gain of a native judge here is NOT the interpreter lock, it is (a) the Rust search
being available for these functions at all, and (b) compiling candidates in parallel in private folders instead of one at a time
in the shared tree.

## The native judge

A plan of `kind: objdiff` (`processor: "objdiff"` in the plan file, `app/deep_objdiff_plan.py`), judged by `gateway/src/deep_objdiff.rs`
as another `Linker` of the existing `Shared` judge (so records, the engine's rows/fingerprints, `authoritative_for`, Stop and the
counters are the existing ones):

* **Compile.** The unit's own compile command comes from the build system once (`ninja -t commands <object>`), is checked to be ONE
  plain compiler invocation, and kept with `{src}` and `{obj}` in place of the source and the object; dependency-file flags
  (`-MMD`, `-MF x`, ...) are removed (they would write the shared tree's `.d` files). The candidate is the unit's file text with the
  current definition's span replaced (the plan carries the file text and the byte span; Python's `_place` does the same for a
  definition with nothing around it), written next to the real source under a private name (so relative `#include "x.h"` and `-I`
  paths resolve as they do for the real file; a `#line 1 "<source>"` first line keeps `__FILE__` and debug names identical),
  compiled with the project root as the working directory into a private object, and deleted again.
* **Compare.** The pinned `objdiff-cli` is run exactly as `ForkProject.diff` runs it (same options), against the plan's target
  (the verified object view, made once), and its JSON is read the way `objdiff._diff` reads it: the symbol's function (an undefined
  reference is not it), `match_percent`, every function of the unit with its percent (`None` when the object does not define it).
* **Score.** `scaled(pct, n_insns)`. The candidate is an exact match when `pct >= 100`, and then, like every candidate that
  matches or beats the best, it is handed to the app's judge, which owns the literal-constant check, the LTCG mapping checks, the
  image verification and the recorded verdict.
* **Declined (the app's judge judges it):** any candidate that is not exactly one function definition (extra includes, defines,
  declarations, a leading comment, pragmas), that mentions assembly (`_CHEAT`), that breaks a protected function (Python records
  it as REJECTED with its own score held), objdiff errors, MIPS section-address retries (`_run_compatible`), anything the plan could
  not describe.

The plan is `None` (and the search keeps the app's judge) unless ALL of these hold; each reason is named in the search log:
the unit builds with ninja (no `custom_args`, no docker-only macOS project), the object and the source are inside the project, the
source is C/C++ (not `.s`), the unit has no symbol mappings (project-mode objdiff config), the unit is not linked into the game
(`source_is_linked`) and has no `rom_reference_manifest`, the saved object is not stale, the current definition is found in the
file (not parked in an `#if` or a pragma wrapper) and equals the draft, the unit's compile command is a single plain invocation,
and the unit's file has no assembly placeholders (`INCLUDE_ASM`, `GLOBAL_ASM`, `INCLUDE_RODATA_FN`: objdiff's "stub" exclusion).

## What is not native

* Recording: `deep_records.rs` writes the ROM-mode scope; for a fork project only the app's judge records what it judges (every
  candidate that matches or beats the best), so a native miss leaves no record in a fork project. (A gap; a ROADMAP item.)
* Units with symbol mappings, linked units, `make` projects, docker-only projects, nested scaffold units, C++ structors renamed in the
  config, and every console whose compiler is not installed on a machine this was written on (see `ROADMAP.md`): they keep the app's
  judge, and the search runs in Rust with it (the child's loop, workers, budgets and Stop) when `DECOMP_RUST_OBJDIFF=on`.

## The switch and the supervisor

`DECOMP_RUST_OBJDIFF=on|off` (default off). When on, `rust_permuter._eligible` no longer refuses a fork project; the child gets the
plan (`--judge rust --judge-plan`) when there is one, and always `--draft-source` (the current definition: a fork keeps its saved C
in the project file, not in the database's `best_source`). Without a plan the child searches with the app's judge only.
