---
title: m2c's halfword loop counter carried in a word's high half is an s16 counter (KMC GCC 2.7.2)
kind: function
compiler: KMC GCC 2.7.2 (gcc-2.7.2-kmc) -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

An N64 racing game's scene reset (83 instructions, KMC GCC 2.7.2, `-G0 -mips3 -mgp32 -mfp32 -O2`): a run of calls,
then a guarded `do`/`while` over a table of records calling a function with each record's first halfword. The target
keeps the counter in `$s0` and re-extends it at the loop's head (`sll $a0, $s0, 0x10; sra $a0, $a0, 0x10`), steps it
as `addiu $v0, $s0, 1; move $s0, $v0`, and puts the head's `sll` in the back branch's delay slot. m2c wrote the counter
as a word holding the value in its high half:

```c
s32 var_a0;
...
var_a0 = 0 << 0x10;
do {
    clearSceneSlotHeader(gSceneSlots[var_a0 >> 0x10].f0);
    var_a0 = (var_a0 + 1);
    temp_v0_b1 = var_a0;          /* s16 */
    var_a0 = var_a0 << 0x10;
} while (temp_v0_b1 < gSceneSlotCount);
```

As written this adds 1 to the shifted value, so it is not even the same program.

The source change, and the measured result before and after (scores, the judge used):

The counter retyped `s16` and the step written through the narrow temporary, as the matched sibling that resets the
same table does:

```c
s16 var_a0;
...
var_a0 = 0;
do {
    clearSceneSlotHeader(gSceneSlots[var_a0].f0);
    temp_v0_b1 = var_a0 + 1;
    var_a0 = temp_v0_b1;
} while (temp_v0_b1 < gSceneSlotCount);
```

180 -> 0 (the app's judge, `fast_judge.py` and `compile_and_diff`), from the saved best (with its `do { } while (0)`
fence) and from its plain form alike. decomp-repair rule `shifted_halfword_counter_loop` (PR #4108) offers both edits as
one child.

Failed experiments that would otherwise be repeated:

- The loop rewritten with the counter left `s32`: 630 (worse than 180). The retype and the loop only pay off together.
- The counter as a fresh block-local `s16` inside the guard (`{ s16 i = 0; s16 n; do { ... } while (n < N); }`): 100.
  Re-using m2c's function-wide variable, zeroed again inside the guard or not, is 0.
- Every child of the pinned library (0.6.716, 532 children, `prove_chain --families all`) and of decomp-repair main
  before the rule (`propose`, 72 and 83 children) left it at 180.

What is controlled evidence and what is one function:

One function. The matched sibling (the same table walked with `s16 slot; nextSlot = slot + 1; slot = nextSlot;`) is the
second instance of the source idiom, but it was not measured from an m2c draft.
