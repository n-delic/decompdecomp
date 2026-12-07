---
title: frame size only local folds
kind: finding
compiler: IDO 7.1 -O2 -mips2 -G 0 (N64)
evidence: observation
date: 2026-12-06
---

What the function (or case) looked like and the exact compiler and flags:

An N64 game built with IDO 7.1 `-O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`. m2c's
output names every intermediate (`temp_a0 = arg0 + 0x498; sp2C = temp_a0;`). Functions of 40 to 100 instructions
matched the target instruction for instruction except `addiu $sp, $sp, -N` (and the slot offsets that follow from it).
The judge scores such a candidate no better, often worse, than the original (a frame 0x10 smaller moved every slot
row), so a search that keeps only improving steps never takes the fold.

The source change, and the measured result before and after (scores, the judge used):

IDO gives each declared local a slot in the frame, also one the optimiser keeps in a register all the time. Frame
size therefore follows the number of locals, in 4-byte slots rounded to the 8-byte frame. Folds that matched
(each by hand, the judge saying byte-identical):

- relay: `temp_a0 = X; sp2C = temp_a0;` becomes `sp2C = X;` and later reads of `temp_a0` read `sp2C` (frames 0x50 to
  0x40: two functions; a third, `sp1C = arg0 + 0x365C`, went 4 to 2).
- address local: `sp30 = arg0 + 4; sp2C = arg0 + 6;` used only as call arguments, written inline (0x40 to 0x38).
- call result stored then read: `t = f(); FIELD = t; g(t, 0x52);` becomes `FIELD = f(); g(FIELD, 0x52);` (0x30 to
  0x28).
- parameter copy chain: `var_a3 = arg0; ... arg0 = var_a3; return var_a3;` uses `arg0` only (0x28 to 0x18, 0x20 to
  0x18 twice). The allocator-result temporary stays: dropping it too moved the spill and scored 5.
- single-use field-load temporaries used for a test and one call, written twice inline (0x58 to 0x20).
- two same-type call results each used once as an argument share one local (a slot 4 off, fixed).
- a function of 83 instructions (frame 0x50 to 0x38, exact): `temp_a1..temp_a1_4` into one `sp28`, `temp_s0`
  inlined as `(sp34 + 0x8F4)`, both `func_80305E10(0x1388, 0)` results inlined as arguments, and **`s32 sp34;`
  declared before `void *sp28;`**. After the fold the same frame size came out with the spills in the wrong words
  (sp28 at 0x2c, target 0x28), and every order of the three surviving locals was tried: only declaring the slot
  that sits high first put them right. Declaration order sets the slot of the spilled locals, register-only locals
  included.

The slot rule (observation, not isolated in the compiler source): a spilled local's offset depends on how many
other locals are declared and in which order, so after each fold the survivors' declaration order is a search
dimension of its own. A lone spill that is 4 bytes low or high (five functions) is the same dimension, not padding.
Whether a never-read local that only holds a slot counts as padding is a policy question; none was needed here.

Failed experiments that would otherwise be repeated:

- Folding only the pointer copies (frame 0x40) and merging the two call results while keeping `temp_s0` left the
  frame at 0x40: the register-only `temp_s0` local was the next slot; inlining it as an expression removed it.
- Dropping the Malloc-result temporary together with the copies in a parameter copy chain (score 5).
- Re-reading a field instead of keeping a float local broke `sub.s` in one function; the readback fold is for integer
  results.

What is controlled evidence and what is one function:

Each fold is one function's verified match (about ten functions); the slot-order rule is from a single function whose
orders were all tried. decomp-repair `frame_copy_local_fold` proposes the relay, address, field-readback,
call-result and parameter-chain folds and the declaration orders of the survivors.
