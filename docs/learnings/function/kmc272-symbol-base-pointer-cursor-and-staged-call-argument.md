---
title: A cursor the target adds to a symbol's base register is a base pointer local; a call's loaded argument read before the store beside it (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 129-instruction N64 racer-slot setter in a racing game, KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2` (the function's
profile, unchanged). In one arm it records the racer, sets a slot's animation frame from a halfword table, clears and
sets slot flags over four slots kept in a record at `D + 0xD8`, and looks up a state table. The target's arm head:

```
lui   $s0, %hi(D)
addiu $s0, $s0, %lo(D)
lh    $a0, 0x2($s0)              # the slot: the low half of D's first word
lui   $a1, %hi(T); addu $a1, $a1, $v1
lhu   $a1, %lo(T)($a1)           # the frame argument, loaded first
lui   $at, %hi(G)
sh    $s3, %lo(G)($at)           # G = arg0, between the load and the jal
jal   setSlotAnimFrame
addiu $s1, $s0, 0xD8             # the slot cursor, off the base register
lw    $a0, 0x0($s0)
```

The matching C (the arm's head):

```c
        root = (char *)&D;
        var_s1 = root + 0xD8;
        frame = *(u16 *)(T + (arg0 * 2));
        G = arg0;
        setSlotAnimFrame((s16)*(s32 *)root, frame);
```

The source change, and the measured result before and after (scores, the judge used):

The app's judge (`fast_judge.py`; the 0 confirmed by `compile_and_diff`), scoring version 2:

| source | score |
|---|---|
| saved best: `var_s1 = (char *)D.value + 0xD8; do { } while (0);`, `G = arg0;` before it, `do { setSlotAnimFrame(M, *(u16 *)(T + arg0 * 2)); } while (0);` with `#define M (((short *)&D)[1])` | 225 |
| A: the frame read into a local before `G = arg0;`, the call's fence dropped (`store_after_staged_call_load`) | 165 |
| B: `root = (char *)&D; var_s1 = root + 0xD8;` (cursor fence kept) | 120 |
| A + B | 60 |
| A + B + C: the slot as `(s16)*(s32 *)root` and the cursor's fence dropped | **0** |

- The saved best was unfaithful: it read D's word and added 0xD8 (`lw $v0, ($s0); addiu $s1, $v0, 0xd8`). The faithful
  `(char *)&D + 0xD8` alone is 1338: cse folds it into a symbol of its own (`%hi(D + 0xD8)`) and addresses every other
  access to D from there (`-0xd8($s0)`). A pointer local set to `&D` first keeps the sum `root + 0xD8` an `addiu` off the
  register that holds D (hypothesis: cse's related-value lookup finds the register holding D for `D + 0xD8` once that
  register is a user variable's).
- The store `G = arg0;` written before the call stays above the call's argument load in every placement (inside or
  outside the call's fence, after the cursor, after `root`: 120 each); read into a local first, the load comes first.
- The slot is D's word narrowed (`(s16)*(s32 *)root`, `(s16)root->value`): `lh 0x2($s0)` either way, but the macro's
  halfword view `((short *)root)[1]` is 300-460, and the macro on D itself 60. With the macro, dropping the cursor's
  fence is 460; with the narrowed word through `root`, 0.
- A typed record (`struct { s32 value; s8 pad[0xD4]; s32 slots[4]; }`, `root->slots`, `(s16)root->value`) matched the
  same; the loop's spelling (`*var_s1` with `+= 1` or `temp = *(s32 *)var_s1` with `+= 4`) and whether the other reads of
  D go through `root` change nothing.

decomp-repair rule `store_after_staged_call_load` (#4125) writes A (225 -> 165 on the saved best, 120 -> 60 after B). B
and C need a fresh local declared with the function's locals and the macro read as D's narrowed word: on the repair list
(`symbol_base_pointer_cursor`).

Failed experiments that would otherwise be repeated:

- The cursor `(char *)&D + 0xD8` without a base local, before or after the first call, inside or outside a fence: 1338-1733.
- A typed record read directly (`D.slots[i]` in an index loop, no pointer local): 1473-1728; the loop's giv is then built
  off the slot's address after `clearSlotTreeFlags`, and the base and the cursor share `$s0`.
- `root` with an index loop (`root->slots[i]`) instead of a cursor set before the first call: 1473.
- The store moved anywhere above the call without staging the argument: 120; staging the slot too (`slot = ...; frame =
  ...; G = arg0; f(slot, frame);`): 460; a staged frame inside a fence around the call: 60.
- Every child of decomp-repair main (built 2026-12-22) on the 225 and 120 states: none below them.

What is controlled evidence and what is one function:

One function. Each edit was measured alone and in combination on it; the compiler reasons are hypotheses from the
measured spellings, not read from the passes' source.
