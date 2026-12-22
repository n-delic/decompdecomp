---
title: m2c drops a frame array's first element at 0x10($sp); six zero stores are one chain (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 98-instruction racer update in an N64 racing game (KMC GCC 2.7.2, the function's own profile
`-G0 -mips3 -mgp32 -mfp32 -O2`, unchanged). One arm zeroes six floats, doubles three floats into a frame vector,
adds them to a position, overwrites one result with -200, clears a halfword and four words in an `s16`-counted loop;
the other copies nine floats, decrements a halfword counter and adds a quaternion rate to a quaternion; both meet at
one `quatToRotMatrix` call (`j` with the argument in its slot). m2c's draft scored 4254.

The target stores the first doubled value to `0x10($sp)` and keeps it in `$f2` for the first sum, and stores the
other two to `0x14`/`0x18` and loads them back (frame 0x30). m2c reads `0x10($sp)` as the outgoing-argument area of a
function that calls, so it declares `f32 sp14[2]` and writes element 0's value inline in the sum
(`X(0x744) + (2.0f * X(0x738))`).

The source change, and the measured result before and after (scores, the judge used):

The C that matched (0 at the first compile, app judge): a typed record, `f32 sp10[3]` with all three elements
assigned in order and read by the three sums, the six zero stores as one chained assignment
`a = b = c = d = e = f = 0.0f;` (the target's stores run from the last one written to the first, through one
`mtc1 $zero` register), one `s16 i` for both loops written as plain `for` loops, and the call once after the
`if`/`else` with `if (r->timer <= 0) return;` in the second arm (an `if (timer > 0) { ...; call }` arm is also 0).

Ablations on the exact source (fast_judge): separate zero stores, in either order, 1400; `s32 i`, 2790.

From m2c's draft, `prove_chain.py --families all --max-judged 0`: late_load_store_hoist 2816,
constant_store_chain 1386, assignment_use_sink 661, then the loop and counter families to 126, where no child of
1010 improves. Restoring the dropped element there (`sp14[0] = 2.0f * X(0x738);` first, the element stores in index
order, the 0x808 sum reading `sp14[0]`, the array `[3]`) is 0; with the library's order of the other two element
stores (2 before 1) it is 22. Queued for a builder as repair request 1797958723-0cf4 (it needs address arithmetic,
renumbered subscripts and the target's code, which a JSON rule can't express).

Failed experiments that would otherwise be repeated:

An earlier agent's note: the `mtc1 $a1` is the ordinary o32 float in an integer register after a pointer argument, so
`(void *, f32)` is right; an `s32` bits parameter with `M2C_BITS_F32` was worse (8062). A wider array without the
restored element 0 changes nothing (the library tries `sp14[3]` already).

What is controlled evidence and what is one function:

One function. The m2c shape (a frame array starting at 0x10 in a function that calls, its first element dropped and
inlined) should recur in any o32 GCC function with a small vector in the frame; the chained-zero result agrees with
`constant_store_chain`'s other cases.
