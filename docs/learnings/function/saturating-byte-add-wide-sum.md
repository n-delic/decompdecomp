---
title: Saturating byte add: wide sum, unsigned addend, mask local
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: observation
date: 2026-12-06
---

What the function (or case) looked like and the exact compiler and flags:

A 55-instruction N64 function (KMC GCC 2.7.2, `-G0 -mips3 -mgp32 -mfp32 -O2 -g`; the saved profile lacked `-g` and a
`compiler_experiments` trial found it) that walks a linked list of script nodes, and for each node with a flag set adds a
signed 4-byte addend to a 4-byte colour, clamped to 0..255, one or four rows at a time. The core is
`sum = old + addend; if (addend < 0) r = sum & -(old >= sum); else if (sum < old) r = 0xFF;` on bytes.
The target loads the addend with `lbu`, tests its sign with `sll 24; bgez`, keeps `old` in `$v1`, the sum in `$a1` and
the stored value in `$a0` (`move $a0,$a1` in the branch delay slot), and does `and $a0,$a1,$v0` (sum first).

The source change, and the measured result before and after (scores, the judge used):

Exact judge (`fast_judge`, saved best 320 under the function's own profile, 445 with `-g` added). One edit at a time, each
measured on the running state (rows are the app's differing rows):

| edit (cumulative, in this order) | score |
| --- | --- |
| the m2c best under its own profile / with `-g` added | 320 / 445 |
| sum `s32`, addend `u8`, sign test `(s8) addend < 0`; the loop-weight wrapper and the `repair_nonzero` guard dropped | 485 (own profile) |
| the compare `(old & 0xFF) > (new & 0xFF)` instead of `<` (extension order) | 230 (own profile) |
| profile `-g` added (the epilogue `addiu $sp; jr; nop`) | 200 |
| the byte counter's `+= 1` after the store, not before the clamp | 140 |
| the two outer inits swapped (offset first) | 170 (the registers come right, the delay slot is still a nop) |
| sum written `addend + old` | 165 |
| `mask = -(cmp); r = sum & mask;` | 160 |
| the outer counter's `= 0` above the guarded `if` (fills the `beqz` delay slot), the `if (0) goto` scaffold dropped | 30 (counter and offset registers exchanged) |
| that `= 0` inside one `do { } while (0)` | 0 |

Final: 0 under `-G0 -mips3 -mgp32 -mfp32 -O2 -g`, recorded as matched by the app after `suggest(trial_id=...)`.

Why each step helps (hypotheses; the compiler source was read only for the allocation priority and the delay-slot
fill rules, not for the operand-order ones): an `s8` addend makes the load `lb` and widens the sum, so the byte
compare is on `u8` copies; cse orders a commutative operand pair by quantity number, so the operand written first
is not the first operand; a negated compare used directly as an `and` operand gets the mask first, a local gets the sum
first; reorg fills a conditional branch's delay slot from above only with an insn in the same block, so the counter's
init has to sit before the `if`, and the counter then needs one more loop-depth weight to outrank the offset
(`floor_log2(refs) * refs / live`: 0.943 against 1.0).

Failed experiments that would otherwise be repeated:

- Declaration order (400 random shuffles, no effect), `u32` instead of `s32` for the sum, `s32` for the old byte
  (680-980), `(0 - cmp)` or `cmp ? -1 : 0` or `* -1` for the mask (the same registers).
- `prove_chain --families all` from the m2c best under the saved profile: no child improved on 320 in 400 judged
  variants; the steps are only good together.
- Writing the offset as `base + 0x10C + i * 4` (loop.c's giv): the same registers, since the giv's priority is the same.

What is controlled evidence and what is one function:

One function. The effect of each edit was measured with the exact judge; the library family
`saturating_byte_add_wide` (decomp-repair) emits the four spelling steps as one child, with each alone as another.
The counter init hoist and the loop-weight wrapper are existing families (`guard_counter_init_hoist`,
`loop_weight_repairs`).
