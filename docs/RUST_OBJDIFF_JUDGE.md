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

* **Compile.** The unit's own compile command comes from the build system once (`ninja -t commands <object>`) and is kept with
  `{src}` and `{obj}` in place of the source and the object; dependency-file flags (`-MMD`, `-MF x`, ...) are removed (they would
  write the shared tree's `.d` files). It may be several commands joined by `&&`, the usual N64 shapes: IDO's
  `cc ... && python3 tools/set_o32abi_bit.py x.o`, GCC 2.7.2's `(export COMPILER_PATH=...; gcc ...) && strip x.o`, and
  `cpp ... -o x.o.i && wibo cc1 x.o.i -o x.o.s && python3 modern-asn64.py as x.o.s -o x.o`. Variables set for a command become
  `env A=b cmd` (no shell runs). The first command is the compiler; every later one must be an object tool (`FOLLOW_PROGRAMS`:
  strip, objcopy, as, gcc, cpp, cc1, wibo, or Python running `set_o32abi_bit.py` / `modern-asn64.py` from inside the project) and
  must work on the object's own files: the object and the files named after it (`x.o.i`, `x.o.s`, `x.o_`) all become the
  candidate's private files (`{obj}.i`, ...), so no step writes into the shared tree. A syntax check (`gcc -fsyntax-only`) may
  come anywhere: it writes nothing once its dependency flags are gone and runs on the private source. strip and objcopy keep a
  source path they are given literally (`strip x.o -N src/x.c` names a symbol, not the file).
* **Make projects.** There is no `ninja -t commands`; the recipe comes from a dry run of the project's own make with the app's
  invocation and environment (`ForkProject.build_invocation`, the one `_execute` uses: GNU make on macOS, the project's tools and
  Python first on PATH, the console's variables, `custom_args`): `make <args> -n -W <source> <object>`. The plan's baseline has
  just built the unit, so nothing but the object is out of date, and `-W` (what if the source were new) prints exactly the
  object's own lines. Each line is its own shell and make stops at the first that fails, so the lines are `&&` steps. Left out:
  `echo`/`printf`/`true` messages and `mkdir -p` of folders that already exist in the tree (the object is private). An
  `export A=b && cc ...` line becomes `env A=b cc ...`. Programs are resolved on the build's PATH and the variables the build
  sets are given to every step (`env K=V ...`), so the candidate runs the same compiler the build does. Declined, with the
  reason: a make that runs in another folder (`-C`), a Docker-only project, a recursive make (`$(MAKE)`, `make[1]:` lines), any
  shell expansion left in a line (`$`, backquotes, `~`, globs), a `mkdir` of a folder that does not exist, a recipe make cannot
  list or that is empty ("Nothing to be done": the object is not made from the source), and everything the ninja rules above
  refuse. The dry run never writes into the tree (checked by test and on clones of every make project in a dev home, by
  `git status` and mtimes; only the app's own `.decomp-wtf/build-tools` wrappers, which every build refreshes, are touched by
  `build_invocation`). What a dry run cannot show: make variables that read `MAKEFLAGS` (a Makefile that behaves differently
  under `-n`), and `+` lines, which make runs even then; neither is in the N64 Makefiles seen. Pipes, redirections (but asm-processor's first pass, below), `||`, `;` outside an
  `(export ...;)` and any other program keep the app's judge. Every program is found on the build's own PATH
  (`ForkProject.build_invocation`: the console's tool folders first, the MIPS shims' `mips-linux-gnu-cpp` and the pinned binutils)
  and the build's variables go with it (`env K=V`), for ninja and make alike. The candidate is the unit's file text with the
  current definition's span replaced (the plan carries the file text and the byte span; Python's `_place` does the same for a
  definition with nothing around it). The candidate's code is what Python's `csource.find` spans (`deep_objdiff.rs`
  `python_span`): from the start of the line the name is on, with the lines above that belong to the declaration, to the closing
  brace. Comments on lines of their own around it are left out, as the app leaves them out; a comment on the definition's first
  line comes with the code and then replaces the file's comment above the definition (the plan's `comment_start`,
  `csource.comment_above`), as `_place` does. A function the file does not define yet (no definition, no placeholder) is searched
  from its saved draft (`best_source`) and placed where `_place` puts it (`_insert_in_order`: after the closest earlier function of
  the original the file has, else before the closest later one, else at the end): the plan runs `_insert_in_order` once with a
  mark for the code and carries the file with an empty span there, written next to the real source under a private name (so relative `#include "x.h"` and `-I`
  paths resolve as they do for the real file; a `#line 1 "<source>"` first line keeps `__FILE__` and debug names identical),
  compiled with the project root as the working directory into a private object, and deleted again.
* **Assembly placeholders.** Other functions of the unit may still be `INCLUDE_ASM`/`GLOBAL_ASM`: Python's judge builds the
  file as it is and diffs one symbol (objdiff's stub exclusion is only the progress report's, `objdiff._exclude_stubs`), and the
  placeholders' `.include "asm/..."` paths are relative to the project root, which is the private compile's working directory too,
  so they assemble the same. Declined: a function that is itself still a placeholder.
* **asm-processor.** A `GLOBAL_ASM` unit compiles in three steps: `python3 tools/asm-processor/asm_processor.py -O2 src/x.c >
  build/src/x.c` (the C with each block replaced by a stand-in), the compiler on `build/src/x.c`, then
  `asm_processor.py -O2 src/x.c --post-process build/src/x.o --assembler "..."` (the blocks assembled into the object). The plan
  takes exactly that shape (the project's own `asm_processor.py`, the first pass before the compiler and redirected into a file
  the compile then reads, the second after it on the object): the redirection is the only one the plan accepts, and it becomes
  that step's `stdout` in the plan, a private `{obj}.asmproc.c`. asm-processor reads the C file itself and names it in its output
  (`#line 1 "<the file it read>"`), so the candidate is written WITHOUT the plan's own `#line` (`asm_processor: true`), and the
  gateway turns the private file's name in asm-processor's `#line` lines into the tree's (`deep_objdiff.rs` `as_the_trees`): the
  compiler then reads the same text the tree's build would, but for the candidate. Declined: `--convert-statics
  global-with-filename` (names statics after the file read), a redirection anywhere else, asm-processor in any other order, and
  asm-processor in another shape when the unit has placeholders (`build.py`'s, which reads the file the same way).
* **Candidate scaffold units** (`autopilot_scaffold`: a C file the app made for a source-less unit, `forks/scaffold.py`). The app
  builds one with the project's own C rule in a temporary manifest (`ninja_candidates.manifest`: `include build.ninja` plus one
  edge); the plan reads that manifest's command, and falls back to the project's own graph exactly when the app's build does (two
  rules for the object, or no C rule but a real edge). A nested scaffold built by make in a sub-project (`autopilot_build_dir`:
  `make -C game <args> <object>`, `ForkProject.build_unit`) is planned from that make's dry run (`make -C game --no-print-directory
  <args> -n -W <source> <object>`, the paths from the sub-project), after the same checks `build_unit` makes; its commands run in
  the sub-project (the plan's `compile_cwd`), the candidate's `#line` names the source as the sub-project's compile does, and
  objdiff still runs from the project root.
* **Compare.** The pinned `objdiff-cli` is run exactly as `ForkProject.diff` runs it (same options), against the plan's target
  (the verified object view, made once), and its JSON is read the way `objdiff._diff` reads it: the symbol's function (an undefined
  reference is not it), `match_percent`, every function of the unit with its percent (`None` when the object does not define it).
* **Score.** `scaled(pct, n_insns)`. The candidate is an exact match when `pct >= 100`, and then, like every candidate that
  matches or beats the best, it is handed to the app's judge, which owns the literal-constant check, the LTCG mapping checks, the
  image verification and the recorded verdict.
* **Declined (the app's judge judges it):** any candidate that is not exactly one function definition and comments (extra
  includes, defines, declarations, pragmas), that mentions assembly (`_CHEAT`), that breaks a protected function (Python records
  it as REJECTED with its own score held), objdiff errors, MIPS section-address retries (`_run_compatible`), anything the plan could
  not describe.

The plan is `None` (and the search keeps the app's judge) unless ALL of these hold; each reason is named in the search log:
the unit builds with ninja (no `custom_args`) or with make in the project's own folder (no docker-only macOS project), the object and the source are inside the project, the
source is C/C++ (not `.s`), the unit has no symbol mappings (project-mode objdiff config), the unit is not linked into the game
(`source_is_linked`) and has no `rom_reference_manifest`, the saved object is not stale, the current definition is found in the
file (not parked in an `#if` or a pragma wrapper, not an assembly placeholder itself) and equals the draft, or the file has none
and the function has a saved draft, the unit's compile is
the compiler plus known object tools on its own files (above, asm-processor's two passes included), every program it runs is
installed, and a unit with assembly placeholders builds through asm-processor only in its usual two passes.

## What is not native

* Recording: `deep_records.rs` writes the ROM-mode scope; for a fork project only the app's judge records what it judges (every
  candidate that matches or beats the best), so a native miss leaves no record in a fork project. (A gap; a ROADMAP item.)
* Units with symbol mappings, linked units, make recipes a dry run cannot reproduce exactly (above), docker-only projects, C++ structors renamed in the
  config, and every console whose compiler is not installed on a machine this was written on (see `ROADMAP.md`): they keep the app's
  judge, and the search runs in Rust with it (the child's loop, workers, budgets and Stop) when `DECOMP_RUST_OBJDIFF=on`.

## The switch and the supervisor

`DECOMP_RUST_OBJDIFF=on|off` (default off). When on, `rust_permuter._eligible` no longer refuses a fork project; the child gets the
plan (`--judge rust --judge-plan`) when there is one, and always `--draft-source` (the current definition: a fork keeps its saved C
in the project file, not in the database's `best_source`). Without a plan the child searches with the app's judge only.
