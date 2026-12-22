---
title: A dead store opening m2c's else arm is the delay slot's value on the taken path (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 13-instruction N64 leaf (KMC GCC 2.7.2, `-G0 -mips3 -mgp32 -mfp32 -O2`) that returns the previous track segment,
wrapping from the first (or zero) to the last. The target tests `(seg == start) | (seg == 0)` with `sltiu`/`xor`/`or`,
then `beqz $v0, end` with `addiu $v0, $a0, -1` in the delay slot; the fallthrough overwrites `$v0` with `count - 1`.
The m2c draft read it as

```c
if (((arg0 == start) | (arg0 == 0)) == 0) { v = arg0; } else { v = arg0 - 1; v = count - 1; }
```

The else arm's first store is dead: it is the delay slot, which runs on both paths, so the taken path returns
`arg0 - 1`, not `arg0`. The judge's only differing row was `move $v0, $a0` where the target has `addiu $v0, $a0, -1`.

The source change, and the measured result before and after (scores, the judge used):

Then arm `v = arg0 - 1;`, the dead store dropped: 200 -> 0 (`fast_judge.py`, then the app's `compile_and_diff`). The
plain form a developer would write matches as well, in either spelling:
`if ((seg == start) || (seg == 0)) return count - 1; return seg - 1;` (and with `|`): 0.

The library had no step for it: the pinned v0.6.716 (`prove_chain.py --families all`) and current main's
`decomprepair propose` gave 23 children from the draft, none below 200. decomp-repair rule
`else_dead_slot_value_into_then` (RetroReversing/decomp-repair#4111) now writes the then arm from the dead store,
gated on a non-likely conditional branch whose slot register the next instruction overwrites without reading.

Failed experiments that would otherwise be repeated:

None by hand; the first faithful rewrite matched. The library's 23 children of the draft (entry parameter copies,
phantom wide locals, storage classes, temporary hoists) all stay at 200: none touches the arm's value.

What is controlled evidence and what is one function:

One function. The rule's negative cases are controlled: no child on the matched C, on an overwrite that reads the
variable (`v = v + G;`, the store not dead), or on a listing where the instruction after the slot reads its register.
