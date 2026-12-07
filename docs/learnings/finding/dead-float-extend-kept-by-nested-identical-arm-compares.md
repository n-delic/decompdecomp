---
title: A dead lwc1 + cvt.d.s survives a two-level identical-arm compare that jump2 deletes
kind: finding
compiler: SN64 GCC 2.8.1 -G0 -mips3 -O2 -mfp32
evidence: observation
date: 2026-12-02
---

What the function (or case) looked like and the exact compiler and flags:
The 148-instruction N64 combo handler from `experiment/dead-float-extend-kept-in-prologue.md`: two guarded
`lwc1 $f2, 0xDC($a0); cvt.d.s $f2, $f2` whose result nothing reads, after a call, under `sn-n64-281`. Saved best 310 after
212 attempts (a volatile read kept only the `lwc1`).

The source change, and the measured result before and after (scores, the judge used):
The rule (jump.c `delete_computation`, read in the 2.8.1 source): when jump2 deletes a branch whose arms it cross-jumped,
it deletes the compare and walks back from it over plain insns, deleting the setter of every register that has a
`REG_DEAD` note on the compare. The walk stops at a label, a jump or a call, or at an insn that reads the register.
So keep the conversion with two compares, nested:

```c
if (B->anim == 0x18B) {
    f = B->frame;
    if (f > 0.0) { if (f < 1.0) { R } else { R } } else { R }
} else {
    R
}
```

`f > 0.0` is not `f`'s last use (no `REG_DEAD f`, its walk never reaches the `cvt`); `f < 1.0` is, but it sits after the
outer branch, so its walk stops there. Both compares survive flow (identical arms are only merged by jump2's
cross-jumping), and jump2 merges every copy of `R` back into one. `R` is the straight-line run after the `if`
(here the beat update, its `% 144` and the `updateComboInput(0)` call: without the call 460, with it 0); for the first
read, which is followed directly by the second `if`, `R` is that `if`'s pointer load (`q = gComboActorB;`, the next `if`
reading `q`). Together with the per-function `-mfp32` profile (the double in `$f2`, the compare's `0.0` in `$f0`):
310 -> 0 (app judge). decomp-repair `dead_float_extend_keep` (0.6.643) writes it from the saved best in one child.

Failed experiments that would otherwise be repeated:
One-level identical-arm compares inside the `if` (1655: the walk deletes the `cvt`, and then the whole `if`);
two sequential compares on `f` (2815: the first one's labels die before the second one's walk); a copy `g = f` for the
compare (cse merges it); the compare at the join after both `if`s (1557, `f` uninitialised on the no-`if` path, live
across the first call, `$f20`).

What is controlled evidence and what is one function:
One function; the delete_computation reading is from the compiler source. The scaffolding is not the original's
source (a developer would not write identical arms), so the match relies on it: see the function's notes.
