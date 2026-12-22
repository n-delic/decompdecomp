---
title: A float local reused for a later product is a fresh set-once local written after the trunc (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

An N64 racing game's per-racer update (183 instructions, gcc-2.7.2-kmc `-G0 -mips3 -mgp32 -mfp32 -O2`, the
function's own profile). In one block it computes two float sums before a `bne`: an integer speed class,
`tA = (s32)((|a| + |b| + |c|) * 0.4f)`, a state word `v = p->w660`, and a spin value `(|d| + |e| + |f|) * |g|`
that a later table search compares. The target ends the block `lw $v1, 0x660; trunc.w.s $f4, $f6; mfc1 $a0, $f4;
li $v0, 10; bne $v1, $v0; mul.s $f2, $f2, $f0`: the product sits in the branch's delay slot. Ours had the
`mul.s` above the `lw`, the trunc's scratch in `$f0` (which the `mul.s` reads, so reorg could not move it past
the trunc) and `move $a1, $zero` in the slot. The saved best (605) also had m2c's `if (v == 10) { .. goto
block_15; } else { block_15: .. }`, which hides the target's `j` from the then-arm to the else-arm's join.

The source change, and the measured result before and after (scores, the judge used):

Measured with the app's judge (`fast_judge.Judge`), confirmed by `compile_and_diff` (matched, 183 instructions).

1. The product's local: m2c reused `temp_fv1`, which already held an unrelated product (`p->f454 * p->f8AC`)
   earlier in the function. Gave the later value a fresh `f32 spin;`, set once in one statement, and wrote the
   three statements as trunc, load, product, with the search's `do { } while (0)` fence around them dropped.
   605 -> 270. Why (sched.c, read from `passes.py --sched-verbose`): at T-2 of the backward pass the ready list was
   `fix_truncsfsi2 (7f000001)`, `mulsf3 (a)`, `li (7f000001)`. `birthing_insn_p` boosts an insn whose destination
   is set exactly once; the reused local had two sets, so the product kept priority 10 and went above the trunc.
   Set once, both are boosted and the tie goes by insn order, so the product's statement has to come after the
   trunc's (see finding/sched1-birthing-priority-and-store-order.md).
2. From 270 the library finished alone (`prove_chain.py --families all --max-judged 1800`):
   `label_assignment_sink` 210, `label_run_copy` 10, `statement_into_next_block` 0. By hand the same step is
   `if (v == 10) { r = 0; if (a == v && b == a && c == b) goto done; } else { r = 0; }` with the reset after
   m2c's label dropped (605 -> 1065 alone on the saved best, 0 with edit 1).

Failed experiments that would otherwise be repeated:

- Any order of the three statements with the fence kept: 605, fresh local or not.
- No fence, the original order (load, trunc, product): 620 reusing the local, 1385 with the fresh one.
- No fence, trunc first, the local reused: 620. All three parts are needed (270).
- On the matched source: the local reused gives 1080, the fresh local set in two statements
  (`spin = sum; spin *= |g|;`) 1370, the fence put back 1065.
- Explicit sum locals for both sums (`sum = ..; spin = ..; tA = sum * 0.4f; spin *= ..;`), all 120 orders: 975 at
  best, because `spin` is then set twice.
- prove_chain on the saved best: no child of 1382 improves on 605 (1351 judged); the current decomp-repair build
  (0.6.1130) `propose` gives no child below 605 either, and none renames the later web. Queued for a builder as
  repair request 1797916451-1eb2.

What is controlled evidence and what is one function:

The scheduler trace (the boosted trunc beside the unboosted product) is controlled: it is the compiler's own `-dS`
dump for these sources. The 605 -> 270 -> 0 path is one function.
