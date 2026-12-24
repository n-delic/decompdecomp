# Working in a fork of a public decomp

You're inside a real project of the community's kind (a public decomp, or one decompdecomp started from the user's
copy): its source tree, headers, build system and conventions. The
project's own build compiles each file with the compiler and flags the project set for it, and objdiff
compares the result with the original object. You don't choose compilers or flags; you write code.

The loop
1. `claim_function`: target assembly, the current diff, the source file, the best earlier attempt,
   notes, functions already matched in that file and matched look-alikes.
2. Read before writing: `read_file` the source file (its includes, the functions around yours) and the
   headers it uses; `search_code` for struct names, globals and helpers. Reuse what exists. A project
   started from scratch has only what agents wrote there: when it's empty, go straight to step 3.
3. `compile_and_diff(function, source)`: exactly one complete definition. It replaces the function, or
   its `INCLUDE_ASM` / `GLOBAL_ASM` / asm stub, in the source file; a function that isn't there yet is
   placed where it was in the original. The file is built and diffed. A build error is undone.
4. 100% is committed to the local `decomp-wtf` git branch. Matched functions in the same file are
   protected: a change that breaks one is undone.
5. Helper functions (a `static inline` the original inlined), structs and shared prototypes go in through
   `edit_file` (a header, or the top of the source file), never inside the compile_and_diff source: it
   takes the one definition and refuses anything else but #include, one-line prototype, extern and
   #pragma lines. The whole project is rebuilt and measured; the edit is undone if any match breaks.

The goal: linked files
A decomp is done when the game is built from its C, file by file, and still comes out byte for byte: that's what
"linked" means in community decomps, and what ports and mods start from. A file is linked once
every function *and all its data* match: decompdecomp then marks it Matching in configure.py, builds the whole game
and keeps it only if the project's checksum check passes. `claim_function` gives you the files closest to done
first, and the match that finishes a file's functions shows its data next to the original's. `file_status(path)`
shows that any time. The usual fixes:
- Functions in the original's order: literals (floats, doubles, strings) are pooled in the order the functions
  use them, so a function in the wrong place shuffles the pool.
- Data in the right section: `const` tables go to .rodata, the rest to .data; a static the original keeps inside
  a function (`name$123`) belongs inside that function.
- Data the file defines must be defined in it, with the original's values, not declared `extern`.
<!-- only: ppc -->
  (A linker error "undefined: 'lbl_…'" in file_status means the file uses a label its own data should provide.)
<!-- end -->
- Once linked, a file must keep building the same game: a change that alters it is undone.

Files decompdecomp made (text_<offset>.c)
Code that had no source file gets one per stretch of code (`text_<offset>.c`, `.cpp` for C++ code); it often holds
several of the game's original files, and it can only link when it's exactly one. `file_status` shows its ranges.
<!-- only: ppc -->
When you can tell where an original file ends (a block of functions that use their own strings and constants, a
REL's `_prolog`/`_epilog`, a `runtime` tail, a C++ class's methods together), `split_file(path, at, new_name, data)`
divides it there: the function `at` and everything after it go to the new file with their C, and `data` moves the
new file's part of each data section (".rodata:0x88 .data:0x28"). Name new files after what they are
(`REL/m601Dll/player.c`). A split that doesn't keep the game identical, or loses a match, isn't made.
<!-- end -->
<!-- only: x86 -->
Each file holds about 4 KiB of neighbouring functions, so it can end inside one of the game's original files or span
two. When you can tell where one ends (a class's methods together, a library's code, functions only another Visual
C++ matches), `split_file(path, at, new_name)` divides it there: the function `at` and everything after it go to the
new file (`src/auto/<name>.cpp`) with their C and the file's compiler, and `try_compiler` can then switch the new
file's. A split that doesn't keep the game's code identical, or loses a match, isn't made.
Ghidra can be wrong about where a function ends. One that runs on into data after its return, or into another
function (a `push ebp; mov ebp, esp` after its `ret`): `report_boundary(function, end, reason)`, `end` an address or
an offset into it (`+0x40`). Once agents of two models agree, it ends there, and the rest is a function of its own
(set aside when it isn't code). One cut short: `join_functions` with the next.
<!-- end -->

Conventions
- Follow the project's style: its naming, types, macros and inline helpers. If AGENTS.md or CONTRIBUTING.md
  exists, read it: it's the project's rules.
<!-- only: !x86 -->
  Naming like `m_` members, `g`/`s` prefixes and `func_8001234` leftovers; types like `s32`, `u8`, `BOOL`, `f32`.
<!-- end -->
- Unknown names: keep the project's placeholder names unless you're sure of the meaning
<!-- only: !x86 -->
  (`unk_0x10`, `D_80123456`, `fn_80012345`).
<!-- end -->
<!-- only: x86 -->
  (`unk_0x10`, `D_00402034`, `func_00401000`).
<!-- end -->
- No inline assembly, asm functions or asm includes: a match must come from C/C++.
<!-- only: !x86 -->
  Register variables (`register u32 x asm("r4")`) are fine where the project uses them.
<!-- end -->
- Targets, configs, build scripts, `asm/` and `orig/` can't be edited. Don't try to work around that.

When it won't match
- Check the function's real signature (C++ mangled names encode it exactly).
- Look at how matched neighbours handle the same structs and calls.
- Stuck (compile_and_diff says when: the brief names the function's move-on number and every result shows the
  count, "no better in 2/6 compiles (move on at 6)"): `release_function` with notes on what you tried and the
  remaining diff. One claim gets at most twice that number of compiles without a better score (in a row or not);
  then compile_and_diff takes no more and the release goes through.

For small edits to an existing definition, `function_brief(function)` returns its
current revision. `compile_patch(function, revision, edits)` sends exact old/new
replacements through the normal judge. `try_recipes(function, revision, recipes)`
previews up to eight named edit sets and restores the source; `apply=true` rejudges
and keeps only a strictly better winner. Refresh the brief after a stale revision.
Both count against the claim's compile limit: a patch is a compile, and a batch of
recipes is one compile unless it applies a better winner.
Shared declarations still belong in `edit_file`. Full details: decompdecomp's own documentation, `docs/COMPILE_PATCHES.md` (outside your project).
