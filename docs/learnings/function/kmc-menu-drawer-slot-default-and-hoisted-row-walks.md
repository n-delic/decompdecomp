---
title: A menu drawer from m2c's draft: the delay-slot default m2c dropped, hoisted-temp row walks, a matched callee's prototype
kind: function
compiler: KMC GCC 2.7.2 -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 262-instruction N64 menu drawer (KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2`, the function's own profile). It sets
`x` and `y` from two byte flags, walks one zero-terminated row of an `s32 T[][11]` table and then, depending on a flag,
either a row of an `s32 T[][3]` table plus a pair of toggle-coloured right-aligned entries, or a row of another
`s32 T[][3]` table. Each walk calls `applyValueByMode(getCenteredTextX(T[G][i], x), y, T[G][i]); y += advance();`.
The saved best was m2c's draft at 4058. Two matched neighbours in the same file (81% and 75% similar) have the same
`x`/`y` set-up, the same walks as `for (i = 0; T[G][i] != 0; i++)` and the same toggle pair.

The source change, and the measured result before and after (scores, the judge used):

- Adapting the neighbours' C (their prototypes, `s32` locals, `for` walks over `s32 T[][N]` externs, the toggle pair
  from the second neighbour) scored 10 at once. The last row: `y + 0xF` lives in a new register (`addiu $s0, $s1, 0xf`)
  where `y += 0xF;` reuses `y`'s. Writing `y + 0xF` in both calls (or a second local) gives 0, and
  `later_operation_reuse` finds that step by itself. 4058 -> 10 -> 0 (the app's judge).
- From m2c's draft, the minimal edits are three that only pay off together. Each alone and in pairs:
  - `x` initialisation alone: 3628
  - walks as `T[G][i]` alone: 1445
  - `s16 y` as `s32` alone: 5458
  - walks + `s32`: 1720
  - all three (with the callee prototypes): 0
- **m2c dropped a delay-slot default.** The target is `beqz $v0, L; addiu $s4, $zero, 0xA0` (an ordinary branch: the
  slot runs on both paths), then `beql $v0, $zero, L2; addiu $s4, $zero, 0xA5`. m2c wrote
  `if (A != 0) { if (B == 0) { x = 0xA5; } } else { x = 0xA0; }`, which leaves `x` unset when `A != 0 && B != 0`.
  The source was `if ((A == 0) || (B != 0)) { x = 0xA0; } else { x = 0xA5; }`; `!(A != 0) || !(B == 0)` compiles the
  same. decomp-repair rule `nested_guard_slot_default_else` (#4496).
- **m2c's row walk with the row global hoisted into a temporary**:
  `t = G; if (*(s32 *)(T + (t * K)) != 0) { o = 0; do { ..(o + ((t * K) + T)).. o += 4; .. } while (*(s32 *)(o + ((G * K) + T)) != 0); }`.
  `t` is only cse carrying the guard's load of `G` into the first read. Three repairs take it to `T[G][o]`, the extern
  retyped:
  - `guarded_offset_do_while_while`'s new fifth site gives `o = 0; while (..(G * K)..)`: 3628 -> 1500
  - `while_offset_element_counter`: 1140
  - `symbol_row_arrays`: 1080
- **The callee's prototype**: m2c's `s32 applyValueByMode();` against the matched `void applyValueByMode(s16, s16, s32)`.
  The target narrows both `s16` arguments (`sll 16; sra 16`) before every call. With the prototype and `narrow_widening`'s
  `s32 y` it gives 0. Without the prototype it stays 1045, and with `s16 y` the prototype changes nothing (1080).
  Repair list 0ee4.

Failed experiments that would otherwise be repeated:

- The walk as a `for` over the byte offset (`for (o = 0; *(s32 *)(o + ((G * K) + T)) != 0; o += 4)`): 450. As a guarded
  do-while over `T[G][i]`: 2049. The `for`/`while` and the subscript are both needed.
- Subscripts a rule could write without touching the declaration, `((s32 (*)[0x2C / 4]) T)[G][i]`,
  `(*(s32 (*)[][0x2C / 4]) T)[G][i]` and `((s32 *)(T + G * 0x2C))[i]`, all score 90. Through a `char T[]` pointer cast
  the table's base is added last (`addu $v0, $v0, $s2` where the target has `addu $v0, $s0, $v0`), so the extern
  itself must be `s32 T[][N]`.
- `x = 0xA0; if (A != 0) { if (B == 0) { x = 0xA5; } }` (the default before the test): 1865. So is
  `if ((A != 0) && (B == 0)) { x = 0xA5; } else { x = 0xA0; }`.
- `symbol_row_arrays` leaves a table the project renamed (any name other than `D_XXXXXXXX`) as the byte sum: 30 instead
  of 0 here. Repair list 9649.
- The saved draft puts `{` on its own line. `guarded_offset_do_while_while`'s first four sites only took K&R braces, so
  they gave no child until #4496 made every site take either style.

What is controlled evidence and what is one function:

One function. Every score is the app's judge (`fast_judge.py`) under the function's own profile. Each repair step was
run with a built `decomprepair` from the draft, and each child was judged; the chain is listed in decomp-repair #4496.
