---
title: IDO 7.1 tentative struct definition + local pointer elides second lui $at across adjacent global stores
kind: finding
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: verified
date: 2026-12-14
families: [tentative_global_pair_struct]
---

What the function (or case) looked like and the exact compiler and flags:

- Project: `aero-fighters-assaul` (N64), function `func_8021EB98` (65 instructions), compiled with `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`.
- Saved best (score 100) had 64/65 identical instructions and only one extra `lui $at, %hi(D_8024E751)` between two adjacent byte stores:
  - Target: `lui $at, %hi(D_8024E750); or $a0, $s1, $zero; lbu $t0, 8($t9); sb $t0, %lo(D_8024E750)($at); lw $t1, 0x48($s0); lbu $t2, 9($t1); sb $t2, %lo(D_8024E751)($at)`.
  - `D_8024E724`, `D_8024E750`, `D_8024E751` are fields (`+0x04`, `+0x30`, `+0x31`) of the global `Sprite` struct `gSpriteDrawObj` (`0x8024E720`).

The source change, and the measured result before and after (scores, the judge used):

- Declaring `MySprite gSpriteDrawObj;` as a tentative (non-`extern`, uninitialized) struct definition and accessing fields through a function-local pointer `MySprite *p = &gSpriteDrawObj;` dropped `fast_judge.py` and MCP `compile_and_diff` from **100 -> 0** (byte-identical).
- Minimal general form implemented as Rust-only `decomp-repair` family `tentative_global_pair_struct`: collapsing adjacent `extern u8 D_8024E750; extern u8 D_8024E751;` into `typedef struct { u8 field_0; u8 field_1; } __repair_tentative_D_8024E750; __repair_tentative_D_8024E750 D_8024E750;` with local `__repair_tentative_D_8024E750 *__ptr_D_8024E750 = &D_8024E750;` also drops both `best.c` and `plain.c` from **100 -> 0** (`fast_judge.py`).
- Hypothesis (not confirmed in IDO source, which is proprietary): accessing via a local pointer `p = &G` prevents `uopt` from CSE-ing `&G` into a base register (`$s1`/`$v1`) after the call, keeping `$at`-based stores, and a tentative (non-`extern`) definition lets `as1` know the adjacent fields share `%hi` so it elides the second `lui $at`.

Failed experiments that would otherwise be repeated:

- `extern MySprite gSpriteDrawObj;` with direct `gSpriteDrawObj.field` accesses: score **650** (`uopt` reuses `$s1` for `4($s1)`, `0x30($s1)`, `0x31($s1)`).
- `extern MySprite gSpriteDrawObj;` with `MySprite *p = &gSpriteDrawObj;`: score **100** (keeps `$at`-based stores, but `as1` still emits the second `lui $at` for `extern`).
- `MySprite gSpriteDrawObj = {0};` with `MySprite *p = &gSpriteDrawObj;`: score **1** (0 instruction diffs, but `.data` initializer `00` mismatches ROM `03` at `0x8024E750`).
- `extern struct { u8 a; u8 b; } D_8024E750;` (with or without `volatile` or alignment padding) and `extern u8 D_8024E750[2];`: score **465–500** (`uopt` CSEs `&D_8024E750` into `$v1` via `lui $v1; addiu $v1`).
- Compiler/flag probes on `best.c` and `MySprite`: `ido-5.3 -O2` (100/650), `ido-7.1 -O3` (100/650), `ido-7.1-ncc -O2` (135/685), `ido-7.1 -O1` (7172/10110), `ido-7.1 -O2 -g3` (1005/1555).

What is controlled evidence and what is one function:

- Controlled snippet comparison (`compile_snippet.py ido-7.1`): `extern MySprite gSpriteDrawObj;` with `MySprite *p = &gSpriteDrawObj;` emits 2 `lui $at` instructions around `0x30($at)`/`0x31($at)`, whereas `MySprite gSpriteDrawObj;` and `static MySprite gSpriteDrawObj;` emit 1 shared `lui $at`.
- End-to-end exact match verified on one function (`func_8021EB98`, `aero-fighters-assaul`) via both `fast_judge.py` and MCP `compile_and_diff`, and via `decomprepair run tentative_global_pair_struct` on both `best.c` and `plain.c` (100 -> 0).
