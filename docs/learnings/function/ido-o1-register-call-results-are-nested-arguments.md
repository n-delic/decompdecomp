---
title: IDO -O1: register locals holding call results before a logging call are nested call arguments
kind: function
compiler: ido-5.3 -O1 -mips1 -G 0
evidence: verified
date: 2026-12-22
---

What the function looked like and the exact compiler and flags: a 246-instruction N64 file loader (IDO 5.3
`-O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul`, the project's own profile, unchanged). The saved best held
each clock or size result in `register s32 s0` / `s2` locals, reused by every logging call: `s0 = now();
log(a, b, x, s0);`. What was left was a home at `0x44($sp)` that the target has at `0x3C`, `move $s2, $v0` on the wrong side
of a `jal`, and `move $s2, $v0; sltu $at, $s2, $t8` where the target compares `$v0` directly.

The source change, and the measured result before and after:

1. Every such local written back into the call that reads it, `log(a, b, x, now());`, and the discarded
   `size(D, i); s2 = size(D, i); s0 = now(); log(a, b, s2, s0, p, s0);` as
   `log(a, b, size(D, i), size(D, i), p, now());`: 436 -> 369. IDO keeps a call argument that is itself a call in
   `$s0..$s2` with no declared local.
2. The size test with the call on the right, `if (p->size > avail())` for `if (avail() < p->size)`: 369 -> 164. With the
   call on the left its result is moved to a saved register before the load of the right operand; on the right it is
   compared in `$v0`.
3. The `register` locals nothing reads now dropped (their homes counted in the frame): 164 -> 26.
4. A two-word unused pad between the `sp48` and `sp3C` homes: 26 -> 0, byte-identical in the app's judge.

decomp-repair: step 1 is the rule `saved_call_result_argument_inline` (new; one child with every site, because each site
alone is worse, 446 to 520), then `relational_operand_mirror`, `unused_scalar_local` and `ido_sp_frame_gaps`. A
greedy chain of those four goes from the saved best to 0. `paired_call_argument_inline` does not fire here: it needs a
local with a single use, and m2c reuses one name for every result kept in the same saved register.

Failed experiments that would otherwise be repeated: a third `register` local for the middle result with the locals kept
(541 to 547: the compare then takes `$s3`); the mirrored test while the `register` locals are still declared (436, no
change; earlier agents measured 612 on their form); `(avail() < p->size) != 0` (460, against 205 without it);
`p->size` spelled as a word subscript (no change); unused locals added while the `register` ones stay (644).

What is controlled evidence and what is one function: one function. The effect of the operand order on `$v0` was isolated
with everything else exact (205 -> 0 by that edit alone); the compiler's reason is a hypothesis, IDO's source is not
public. The two pad words are unused locals: what the original declared there is unknown.
