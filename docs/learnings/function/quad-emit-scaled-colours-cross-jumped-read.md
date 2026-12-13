---
title: quad emit scaled colours cross jumped read
kind: function
compiler: SN GCC 2.7.2 (sn-n64-272-0001) -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: verified
date: 2026-12-13
---

What the function (or case) looked like and the exact compiler and flags:

The 4731-instruction quad-drawing routine of an N64 game from `quad-emit-scaled-colours-hoist-priority.md`
(SN GCC 2.7.2, `-G0 -mips3 -O2 -mgas -meb -mhard-float`, no profile change), saved best 905. Its first path's loop
body is one macro (`EMITA`): transform two vertices, depth test, colour scaling and clamps, texture page lookup,
then `if (D_800996C0[tpage].count < 2) { ... } else { cursor = D_800996C0[tpage].head; }` followed by
`if (tpage == D_80092E48 && D_801BEB50 < 0x1D) { ... } else { ... }`.

The source change, and the measured result before and after (scores, the judge used):

One edit from the 905 source, app judge (`fast_judge`, then `setup.py try`): 905 -> 0.

```c
s32 tq;                                              /* function scope */
...
        if (D_800996C0[tpage].count < 2) {
            ...                                      /* ends with the inner if/else of GW stores */
            tq = D_80092E48;
        } else {
            cursor = D_800996C0[tpage].head; tq = D_80092E48;
        }
        if (tpage == tq && D_801BEB50 < 0x1D) {
```

Why (from this compile's dumps): the hoisted element addresses `+0x18`, `+0x34`, `+0x20` had sched1 live lengths
1070, 1068, 1066 (three refs each, priority 28, ties by regno, so `+0x18` and `+0x34` won `$s2`/`$s7`). The two
`lh` of `D_80092E48` make one more instruction inside the loop at sched1: `+0x18` reaches 1072 (27) and the target's
pair wins. jump2 cross-jumps the identical arm tails, so the output has one `lh` where the target has it. Scaffolding
the match still relies on: `zs` and the `zs = 0;` after the first path's loop (without it, 2005).

Failed experiments that would otherwise be repeated (all from the 905 source):

- `prove_chain --families all --max-judged 0`: 1282 children scored, none under 905.
- `(z0 << 1) > 0` (or `z0 + z0 > 0`, `(z0 << 15) > 0`) in the depth test: 105, the extra `sll` stays.
- `((s32)(u16)z0 << 16) >> 16` in the sum or test: 250; `-z0 < 0`: 300.
- A local constant for a mask or compare (`kc = 0x3F` set after the second transform, used in `v2 & kc`): hoisting
  right, `kc` keeps a register: 300; set at the `if` top: 570; else-arm block-local constants: 905 to 14725.
- `do { } while (0)` around the transform statements: 1025 and worse; masks on bytes, booleans and stores; loop-test
  spellings; copies through temporaries; division spellings (if/else that merges); clamp temporaries (310 best);
  delayed copies: 905 or worse.
- The same tail read into `s16` (2335) or `u16` (200); a clamp's next multiply duplicated into both arms: 1310 and
  worse; the `D_801BEB50` read of the same test duplicated instead: 5975.

What is controlled evidence and what is one function:

Verified by the judge on one function. The priority and live-length arithmetic is read from this compile's
`.lreg`/`.greg` dumps; the general rule is `finding/sched1-live-length-cross-jumped-tail.md`. The repair family
`join_test_global_read_arms` (decomp-repair) proposes this edit from the 905 source.
