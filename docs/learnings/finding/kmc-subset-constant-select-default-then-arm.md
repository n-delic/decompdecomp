---
title: A constant select whose default's bits are a subset of the other constant's becomes sltiu/negu/andi/ori unless the default is the inverted test's then arm (GCC 2.7.2 jump.c)
kind: finding
compiler: KMC GCC 2.7.2 (gcc-2.7.2-kmc) -G0 -mips3 -mgp32 -mfp32 -O2
evidence: controlled
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 36-instruction N64 menu text drawer (KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2`) that picks two call arguments
from the same two byte flags, `0xA0`/`0xA5` and then `0x4B`/`0x6B`. The target keeps both selects as branches:

```
beqz  $v0, L          ; slot: addiu $a1, $zero, 0xA0
lbu   $v0, ...
beql  $v0, $zero, L   ; slot: addiu $a1, $zero, 0xA5
L:
```

m2c wrote the first as `v = 0xA0; if ((A != 0) && (B == 0)) { v = 0xA5; }`. Compiled plainly, that is
`sltiu; negu; andi 0xA5; ori $a1, $v0, 0xA0` (600). Sibling menu drawers with the very same `&&` source and the
constants `0x5F`/`0x7A` matched as written.

The cause, read in the compiler's source (`jump.c`, the `x = b; if (...) x = a;` store-flag transform, and
`rtlanal.c` `reg_set_last`): `jump_optimize` converts the select when the insn after the test's jump is the store,
the jump goes to the insn after it, and `reg_set_last` finds the default as a constant, and the constants allow it:
one of them 0, or (case 3, `BRANCH_COST >= 2`; MIPS defines 2 for the R4000 that `-mips3` selects) the bits of one
are a subset of the other's. `0xA0 & 0xA5 == 0xA0`, so it fires; `0x5F & 0x7A` is neither, so the siblings keep
their branch. With the default in the then arm of the inverted test, `if (!(C)) v = K1; else v = K2;`, a label
follows the test's jump, the transform never applies, and reorg's `optimize_skip` fills the likely slot with `K2`
exactly as the target has it. The second select in the same function was already written that way
(`if (!A || B) y = 0x4B; else y = 0x6B;`, which m2c showed as `if (!A || (y = 0x6B, B)) y = 0x4B;`) and was exact.

The source change, and the measured result before and after (scores, the judge used):

The app's judge (`fast_judge.py`, the app's own worker), scoring version 2:

| source | score |
|---|---|
| saved best: m2c's form plus an autopilot `{ long long phantom_wide = temp_a0; }` in the arm | 300 (`bnez; nop` where the target has `beql`) |
| phantom removed (`v = 0xA0; if (A && !B) { v = 0xA5; }`) | 600 (store-flag arithmetic) |
| `if (!A \|\| B) v = 0xA0; else v = 0xA5;` | 0 |
| `if (!((A != 0) && (B == 0))) v = 0xA0; else v = 0xA5;` (the rule's spelling) | 0 |
| both selects as `if (!A \|\| B) .. else ..`, no comma form | 0 (submitted; the app recorded the match) |

decomp-repair rule `likely_select_default_then_arm` (RetroReversing/decomp-repair#4131) writes the last-but-one
form from m2c's `v = K1; if (C) { v = K2; }` when the target has a branch-likely whose slot loads `K2`.

Failed experiments that would otherwise be repeated:

- `if (C) v = 0xA5; else v = 0xA0;` (the library's `default_into_else`): 600. jump.c's if/else hoist puts the
  else-arm constant before the test and the store-flag transform follows.
- `v = (C) ? 0xA5 : 0xA0` inline in the call: 600.
- `v` typed `s16`/`u16`: 600; `u8`: 960; `s8`: 1070.
- `v += 5`, `v |= 5`, `v = v + 5` in the arm, and the default through a constant local (`base = 0xA0; v = base;`):
  600 each. cse makes the store a constant before the jump pass that runs after it, and that pass converts.
- `prove_chain.py --families all` from the phantom-free draft: none of 377 children improved on 600.

What is controlled evidence and what is one function:

The jump.c conditions are read in the compiler's source. The subset rule is controlled within this function and its
siblings: the same `&&` select matched as written with non-subset constants (0x5F/0x7A, three matched menu drawers),
and with the subset pair it converts under every spelling that keeps the default ahead of the test. The fix
itself is one function.
