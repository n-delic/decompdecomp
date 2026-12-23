---
title: IDO uopt gives the $v0 return register a live range in every block that reads a call result; an empty `if (r) {}` there moves a value from $v0 to $v1 with no instruction
kind: finding
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: controlled
date: 2026-12-23
families: [ido_call_result_v0_busy_guarded_vcalls]
---

What the function (or case) looked like and the exact compiler and flags:

An N64 object's "set inactive" method (62 instructions, `ido-7.1 -O2 ...` above), the case of
`experiment/ido-two-child-vcall-vtable-v1-forbidden-ranges.md`: two virtual calls on embedded sub-objects (vtable
pointer in `$v0` in the target), then two `if (c != NULL) { c->flag = 0; c->vcall(...); }` blocks whose vtable
pointer the target loads into `$v1`. Every C and C++ spelling put it in `$v0` (6 register rows, score 30).

The rule (read from uopt's allocator in the n64decomp/ido decompilation, `uoptreg2.c`, and checked with the
`ido-7.1-listing` build's `-Wo,-zdbug:5` table):

- uopt treats the return register as a variable of its own (`r2bitpos[0]`, an `Rmt` register variable). It "appears"
  in the successor block of every call whose return type is not void (the result is read, or popped when discarded),
  and in any block that reads a variable copy-propagated from a call result.
- When the function reads a call result anywhere (so that bit is a colouring candidate), every block where it is
  active gets `$v0` in `regsused`, and every live range in those blocks has `$v0` forbidden. Calls kill it, so its
  range stops at the next call. Nothing is emitted for it.
- So a value that sits alone in a block takes `$v1` instead of `$v0` exactly when that block reads a call result.
  The only result-free reference that survives cfe is a test: `if (r) {}` (or `if (!r) {}`, `if (r);`); `r;`,
  `(void)r;`, `r = r;`, `r + 1;` and `r == 0;` are dropped by cfe and change nothing. The empty `if` is removed later,
  so it costs no instruction.

The source change, and the measured result before and after (scores, the judge used):

From the m2c draft (30, fast_judge and the app's `compile_and_diff`): keep the second sub-object call's result in a
local `r`, write `if (r) {} r = vcall(...);` in the first guarded block and `if (r) {}` before the call in the second,
and type the first sub-object call `void` (`typedef void (*VSV)(void *, f32)`): **30 -> 0**, byte-identical.
Ablations, each one change from the match (ugen listing):
- The first sub-object call left `s32`: its discarded result is popped in the second sub-object call's block, so
  `$v0` is busy there too and that vtable pointer moves to `$v1` (wrong).
- The first guarded call's result not assigned to `r`: `r` then lives across that call and is saved, 3 extra
  instructions and the second block back to `$v0`.
- The second guarded call's result assigned or not: no difference.

The decomp-repair rule `ido_call_result_v0_busy_guarded_vcalls` (RetroReversing/decomp-repair#4749) makes this
rewrite from the draft's shape (checked: one child, score 0; no child without the target's `$v1` load).

Failed experiments that would otherwise be repeated:

- Everything in `experiment/ido-two-child-vcall-vtable-v1-forbidden-ranges.md` (declaration orders, local sharing,
  types, C++ under NCC, other levels): none of them puts a reference to a call result in the guarded blocks.
- `return r` with `r` a call result, any subset of the calls: forbids `$v0` in the after-call blocks only, and `r` is
  stored to the stack (priority below 0), extra instructions.
- A non-void function with no `return`: the exit reads nothing, no effect.

What is controlled evidence and what is one function:

The mechanism is controlled: on one function the listing's `regsused` and `forbidden` sets move exactly with each
added or removed reference, as uopt's source says. The match is one function. A target value in `$v1` with nothing in
`$v0` beside it (the loops in `experiment/ido-loop-vtable-pointer-v1.md`, and another function with the same
`$v0`/`$v1` vtable swap at 15) is the sign to look for a call result read in that block.
