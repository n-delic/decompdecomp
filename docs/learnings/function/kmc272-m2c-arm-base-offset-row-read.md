---
title: m2c's base local set in one arm, a record offset added to its value, and a row product added last (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function looked like: a 35-instruction N64 "previous segment" lookup, the mirror of a matched "next segment"
lookup beside it. `if (a == 0) { if (G.cur > 0) return 0; } else if (a != G.start[G.cur][b]) return a - 1; return
T[b].f0 - 1;`, with the start table at offset 0x2E inside the global (`lui; addiu %lo(G); lh 0($a0); addiu $a0, $a0,
0x2E; sll; addu; sll 4` for `cur * 80`; `sll 16; sra 15` for `b * 2`; `addu; addu; lh`). The target ends with `bnel`
holding `a - 1` in its slot, and the first branch's slot is filled from the shared `T[b]` block (`blez` to the label
after the copied `sll`).

The saved best (625) was m2c's draft: its `__base_G = &G;` was set only inside the `a == 0` arm, so the other path read
it uninitialised; the offset was added to the base's value (`temp = (*__base_G) + 0x2E;`); the read was `*(s32 *)`
and `b` an `s32` parameter.

The source change, and the measured result (the app's isolated judge, `fast_judge.py`; the final source confirmed
byte-identical by `compile_and_diff`):

| edit | alone | with the others |
| --- | --- | --- |
| A: `__base_G = &G;` again before the offset line (faithfulness) | 675 | |
| B: `s16 arg1` (the target copies `$a1` and shifts it by 16) | 415 | |
| C: `*(s16 *)` read (the target's `lh`) | 430 | |
| D: `temp = (int) __base_G + 0x2E;` (the address, not the value) | 920 | A+B+C+D 10 |
| E: the row product in a local, added last: `*(s16 *)((idx + temp) + row)` | | A..E 0 |

Every subset of A..D was scored: only all four reach 10 (BC 220, ABD 205, ACD 220, BCD 220). From 10, adding the row
last without staging it in a local reorders the evaluation (795); the local alone keeps the operand order (10); both
together are 0. `prove_chain --families all` found no improving child from 625 (146 children) nor from 10 (171).

decomp-repair rule `m2c_arm_base_offset_row_read` (RetroReversing/decomp-repair#4202) writes A..E as one child
(0 from the saved best); the single-site children are 415 and 210.

The source the app recorded is the sibling's spelling with m2c's control flow kept:

```c
if (arg0 == 0) {
    if (gTrackStartSegment > 0) { return 0; }
    goto last;
}
p = (TrackStarts *) &gTrackStartSegment;
row = p->cur * 80;
q = p->start[0];
if (arg0 == *(s16 *) ((u8 *) (q + arg1) + row)) {
last:
    return D_80153258[arg1].f0 - 1;
}
return arg0 - 1;
```

Failed experiments that would otherwise be repeated: the same logic as `if/else` with one shared final return (470:
`bne` instead of `bnel`, the `blez` slot filled from the fallthrough), `if (a != 0) { ... } else if ...` (1325),
returning the table read in both places (1125), one result local (925), and any of them with the lookup written inline
as one expression instead of the sibling's `p`/`row`/`q` locals (790 to 2110). `(s16) arg1 * 2` or `<< 1` in the body
instead of an `s16` parameter: 210.

What is controlled evidence and what is one function: the edit table is one function, every subset measured. That
m2c's `goto` into the `if` gives the target's `bnel` and the slot copied from the shared block, where a structured
`if/else` does not, is one function too.
