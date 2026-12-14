---
title: IDO 7.1 as1 schedules lui before sw ra when a call .loc precedes .ent (C++ __sti__)
kind: finding
compiler: ido-7.1 / ido-7.1-ncc -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: controlled
date: 2026-12-14
---

What the function (or case) looked like and the exact compiler and flags:

A 9-instruction N64 wrapper (zero direct callers, paired immediately before a 10-instruction destructor wrapper passing `2` in `$a1`, a 11-instruction C++ constructor, and a 12-instruction C++ destructor) built with `ido-7.1` / `ido-7.1-ncc` (`-O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`):

```mips
addiu $sp, $sp, -0x18
lui   $a0, %hi(D_803481A0)
sw    $ra, 0x14($sp)
jal   func_802938FC
addiu $a0, $a0, %lo(D_803481A0)
lw    $ra, 0x14($sp)
addiu $sp, $sp, 0x18
jr    $ra
nop
```

Every plain C/C++ wrapper `void f(void) { g(&G); }` compiled under `ido-7.1`, `ido-5.3`, or `ido-7.1-ncc` at `-O1`/`-O2`/`-O3` emits `sw $ra, 0x14($sp)` *before* `lui $a0, %hi(G)` (score 60, 2 reordered rows).

Why the retail binary has `lui $a0` before `sw $ra`: the function is a C++ static initializer (`__sti__...`) synthesized by `ido-7.1-ncc` (`edgcpfe`) at the end of its translation unit (`.ent` at EOF line N) whose call `la $4, G; jal __ct__...` carries the `.loc` line number of the earlier global object declaration (line M < N). When `as1` schedules a basic block in which `la $4, G` has a `.loc` line number strictly less than `.ent`'s `.loc`, `as1` schedules `lui $a0, %hi(G)` before `sw $ra, 0x14($sp)`.

The source change, and the measured result before and after (scores, the judge used):

- **Baseline** (`void f(void) { g(&G); }` under `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`): **score 60** (`fast_judge.py` and app judge).
- **Controlled `#line 1` before the call** (reproducing `.loc < .ent` in a standalone C wrapper under the same project-default `ido-7.1 -O2` profile; preprocessor scaffolding):
  ```c
  void f(void) {
  #line 1
      g(&G);
  }
  ```
  **score 0 (byte-identical)** in both `fast_judge.py` and the app judge (`ido-7.1 -O2` and `ido-7.1-ncc -O2`).
- **Alternative without `#line`**: defining a `static` one-line helper *above* `f` and compiling at `-O3` (`ido-7.1 -O3` or `ido-5.3 -O3`) inlines the helper with its earlier `.loc` line number and also scores **0 (byte-identical)** in `fast_judge.py`, though it requires `-O3` and a synthetic helper.

Failed experiments that would otherwise be repeated:

- Switching compiler/flags on the plain wrapper (`ido-5.3`, `ido-7.1`, `ido-7.1-ncc` across `-O1`/`-O2`/`-O3`, `-mips1`/`-mips2`/`-mips3`, `-g3`, with/without `-Wab,-r4300_mul`): all **60** (`-O0` 420, `-g` 260, `-G 8` 250).
- Source variants on the plain wrapper (`return g(&G)`, `extern u8 G[]`, `extern struct S G`, local pointer `p = &G`, `register` local, `volatile`, K&R prototype, C++ `inline` helper at `-O2`, placement `new (&G) Obj()`, same-TU definition of `G` or callee or paired destructor, 1–16 extra `extern`/`typedef` declarations, 1–200 leading blank lines): all **60** or worse.

What is controlled evidence and what is one function:

- **Controlled compiler/assembler proof:**
  1. Compiling `struct Obj { Obj(); int x[5]; }; Obj D_803481A0;` alongside `extern "C" void f(void) { g(&D_803481A0); }` in the **same** `ido-7.1-ncc -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712` invocation (`NCC -S`) emits identical instructions for `__sti__` and `f`, differing only in `.loc 4 1` before `la $4, D_803481A0` in `__sti__` (where `.ent` is at `.loc 4 3`). In the resulting `.o`, `__sti__` has `lui $a0` before `sw $ra` while `f` has `sw $ra` before `lui $a0`.
  2. Assembling the identical `.s` function with `ido-7.1/cc -c -O2 -mips2 -G 0 -non_shared`, varying only the `.loc` directive before `la $4, D_803481A0` (with `.ent` at `.loc 4 3`): `no_loc`, `.loc 4 3`, and `.loc 4 4` all emit `sw $ra` before `lui $a0`, whereas `.loc 4 1` alone emits `lui $a0` before `sw $ra`.
- **One function:** the score-60-to-0 match was verified on one 9-instruction N64 C++ `__sti__` wrapper. Not added as a general `decomp-repair` family because `#line 1` is preprocessor scaffolding specific to standalone C wrappers of synthesized `__sti__` functions.
