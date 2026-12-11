---
title: IDO 7.1 write-only dead-store locals reserve top-down spill slots
kind: finding
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: observation
date: 2026-12-11
families: [write_only_slot_promote]
---

## Case and compiler

Compiler: `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712` (N64).
Observed on a 291-instruction clipping function (`func_802076D8`, frame `0x30`) where m2c emitted write-only dead-store locals (`sp24 = var_fv0;`, `sp20 = var_fv1;`, never read) alongside spilled floats declared as:

```c
f32 var_fv0;  // 0x24($sp)
f32 sp24;     // 0x20($sp) — write-only dead store, never read
f32 sp1C;     // 0x1C($sp)
f32 var_fv1;  // 0x18($sp) — target expects 0x20($sp)
...
f32 sp20;     // write-only dead store, never read
```

Every instruction matched except 12 stack-offset rows (`swc1/lwc1 $f2, 0x18($sp)` vs target `0x20($sp)`).

## Source change and measured result

Dropping all write-only dead-store locals (`sp24`, `sp20`, both declarations and pure assignments) **and** promoting `var_fv1`'s declaration into `sp24`'s vacated slot (`f32 var_fv0; f32 var_fv1; f32 sp1C;`) moved `var_fv1`'s spill slot from `0x18($sp)` to `0x20($sp)` while keeping `var_fv0` at `0x24($sp)` and `sp1C` at `0x1C($sp)`.

- Before: score 12 (12 stack-offset rows), judged with `fast_judge.py` and the app's `compile_and_diff`.
- After: score 0 (byte-identical, 291 instructions).
- Automated in `decomp-repair` family `write_only_slot_promote` (PR #2937): emits the exact byte-identical source at proposal index 0 (5 proposals in 1.3 ms).

## Failed experiments

- Reordering `sp20` alone (moving its declaration around `var_fv1`/`var_fv0`/`sp1C`) scored 12, 21, or 79 because `sp20` was dead and `var_fv1` remained below `sp1C`.
- Adding dummy padding locals after `sp20` or swapping `var_v0`/`var_v1` left score unchanged at 12.
- Dropping write-only locals alone (`write_only_local_drop`) shifts `sp1C` up into `0x20($sp)` instead of `var_fv1`, regressing the score; reordering declarations without dropping the write-only locals leaves the dead stores and misses the pair under `priority_tie_declaration_order`'s use-count-difference cap.

## Scope of evidence

One function (`func_802076D8`, IDO 7.1 `-O2 -mips2 -G 0`), confirming the general IDO 7.1 behavior that declared locals reserve top-down 4-byte frame slots in declaration order even when only written by dead stores.
