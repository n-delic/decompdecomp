---
title: A record table's key read again at an inner loop's head makes it the target's own pointer giv; a 0x10000-stepped giv returned shifted is the counter
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

## Symptom

A 53-instruction N64 node-chain lookup over a table of 0x38-byte records: for each record `i` it compares the record's
key (the halfword just before the table symbol's address) with the argument, then walks two chains from that key
through the records' two link halfwords. The saved best stood at 845, written on `extern char D[]` with
`*(s16 *)(D + 56 * i - 2)` reads and m2c's accumulator `acc += 0x10000; ... return acc >> 16;`.

What the target does that no spelling of the best did:

```
addu  $a2, $zero, $zero     <- the 0x10000-stepped giv starts inside the loop guard
lui   $t5, %hi(D)
addiu $t5, $t5, %lo(D)      <- &D (the inner loop's base), hoisted twice
addiu $t3, $t5, -2          <- the key pointer derived from it, stepped by 0x38
lhu   $v0, 0($t3)
...
lui   $v0, %hi(gRecordCount) <- the count reloaded every iteration
```

## Source change and measured result

Three edits, each measured with the app's judge (fast_judge), from the saved 845:

| edit | alone | with the others |
|---|---|---|
| E1: the table declared as records, `typedef struct { s16 v[28]; } R; extern R D[];`, reads `D[i].v[-1]`, `D[m].v[k]` | 1150 | |
| E2: `return acc >> 16;` written `return (s16) i;` (the accumulator may stay, it is dead) | 620 | |
| E3: the inner loop's `m = key;` written as the table read again, `m = D[i].v[-1];` | 845 | |
| E1+E3 | | 285 |
| E1+E2 | | 1065 |
| E1+E2+E3 | | **0** |

Why (loop.c, read in the installed source):
- With the typed array, `D[i].v[-1]` is a DEST_ADDR giv whose add is the constant `D-2`. Alone, `combine_givs` folds it
  into the `i*56` giv (the giv list is built in reverse, so the multiply's giv reaches it first), giving
  `lui; addu; lhu %lo(D-2)` every iteration. The read again at the `k` loop's head is hoisted out of that loop and is
  an identical giv; it absorbs the first one before the multiply's giv gets to it (`! g2->combined_with`), so the key
  gets its own pointer register. Its start is emitted by strength reduction after the moved invariants, and cse2
  derives it from the inner loop's hoisted `&D`: `addiu $t3, $t5, -2`. cse2 then merges the two loads.
- `move_movables` lowers its threshold by 3 per insn moved and doubles `insn_count` for each insn moved a second time
  (threshold 122 at the start: 60 allocatable registers). The count load is the last invariant considered; it stays in
  the loop only when two invariants were moved twice (the inner `&D` and `-1`). A `base = D;` local at the top of the
  outer body (320) gave the right `-2` but only one twice-moved invariant, so the count was hoisted.
- `(s16) i` returned from a loop is `(i << 16) >> 16`; loop.c makes `i << 16` a giv stepped by `0x10000`, which m2c
  names as a second variable. Returning `(s16) i` (or `i` from an `s16` function) gives it back.

decomp-repair: E2 is the rule `counter_high_half_return` (#4225); E3 is `single_use_inline` (already there); E1 is a
repair request (extend `cast_offset_records`: a negative element and an element-sized index term on `extern char D[]`).

## Failed experiments that would otherwise be repeated

- Every spelling of the key read off the symbol: `((s16 *)D)[i * 28 - 1]`, `((s16 *)&D[i])[-1]`, `*((s16 *)(D + i) - 1)`,
  byte sums: 610 (the `D-2` constant is loaded before the loop and `&D` derived from it).
- A base local set before the loop, read as `((s16 *)&base[i])[-1]` or any sum with `- 2`: 350 (the `-2` stays in the
  load's offset: `move $t3, $t5; lhu -2($t3)`).
- A stepped `s16 *p = (s16 *)base - 1; ... p += 28`: 700-775 (its setup before the loop guard, the count hoisted).
- `while` / `do`-`while` outer loops: 610. The type grid (return, parameter, `m`, `w`, the key's type, casts at the
  compares): 768 combinations, all 320.
- Keeping `extern char D[]` and casting at the reads to a record type: 2185 with E2 and E3.

## What is controlled evidence and what is one function

One function. The loop.c mechanisms (giv combining order, the movable threshold and its doubling) were read in the
compiler source and checked against the loop dumps (`passes.py --save`) of the candidates above.
