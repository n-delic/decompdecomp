---
title: GCC 2.7.2 menu loop: per-arm tail call locals, call before a spilled update, counter-indexed offset bases
kind: function
compiler: SN64 GCC 2.7.2 (sn-n64-272-0001) -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: controlled
date: 2026-12-12
---

What the function (or case) looked like and the exact compiler and flags:

A 948-instruction N64 options-menu loop (SN GCC 2.7.2, `-G0 -mips3 -O2 -mgas -meb -mhard-float`, the function's own
profile, unchanged) whose saved best scored 695. It draws a slider (`if (slide >= 0) ... else ...` then one more draw
call that reads the arms' `x`/`y`), updates a spilled frame timer next to a sprite draw, and draws two volume bars as
loops over `i` that step two byte offsets into a sprite position table.

The source change, and the measured result before and after (scores, the judge used):

Judged with the match-function skill's `fast_judge` (the app's judge), then submitted: the app records 0.

1. 695 to 300. The call after the slider's `if`/`else` made at the end of each arm, `x`/`y` declared in each arm, and
   m2c's sign-bias halving written as `/ 2` (`x = slide + (x = (s32)((u32)slide >> 31)); x >>= 1;` becomes
   `x = slide / 2;`, the `+ 0x1F` arm `x = (slide + 0x1F) / 2;`). sched1's `adjust_priority` launches an insn whose
   destination is set once (`birthing_insn_p`) as soon as it is ready, which scheduling backwards puts right before its
   use: each arm's own `x`, `y` and the compiler's division temporaries are set once, so `move $a1`/`li $a2` come first
   and the halving sits by the `jal`, and jump2 cross-jumps the arms' shared `sra`/`jal`. Each piece alone: the call
   moved with shared `x`/`y` 2380, the division spelling alone 830, per-arm locals with the shift spelling 1180, shared
   variables with division and the call moved 830; one arm keeping `(yOfs) + (pos)` 305.
2. 300 to 20. `do { timer += 6; } while (0); f(...);` (the call reads neither) written `f(...); timer += 6;`. The pseudo's
   add still crosses the call in sched1, reload wraps it in `lw`/`sw`, sched2 interleaves the reload with the argument
   loads and reorg puts the store in the `jal` delay slot, where the target has it. The fence just dropped 500; the
   fenced update after the call 530.
3. 20 to 10 to 0 (one loop each). `for (i = 0; i <= n; i++) { f(*(s16 *)(bytes + offX), *(s16 *)(bytes + offY) + y, ...);
   offX += 4; offY += 4; }` written with a pointer per offset set at the top of the body and indexed by the counter:
   `u8 *offXBase = bytes + 12; u8 *offYBase = bytes + 14;` and `*(s16 *)(offXBase + i * 4)`. Two stepped offsets are two
   bivs, and loop.c ties their reduced pointers' set-up order to their increment order (`loop_iv_list` is prepended, so
   the later biv's set-up comes first); the target's last set-up reuses the base register in place (`addiu $s1,$s1,0xc`)
   while that pointer's increment is in the branch delay slot, which no order of the two increments gives. Indexed by one
   counter both are givs of one biv, set up and stepped in the same order. The `+ 12` must be in its own register:
   `simplify_giv_expr` refuses an add value of `reg + const` ("Both invariant. Only valid if sum is machine operand"),
   and an invariant pointer set at the body's top is moved by loop.c to the preheader after the entry test, where the
   target computes it. Spelled with `s16 *xs = &icon[3].x; ... xs[i * 2]` it matches the same way.

All three are decomp-repair families now (Rust, `REPAIR` declared): `arm_tail_call_locals`, `fenced_update_after_call`,
`loop_offset_invariant_bases`. Run in turn on the saved best through the library's CLI and judged: 300, 20, 0.

Failed experiments that would otherwise be repeated:

For the loops (scores from 20 unless noted): indexing rows `icon[i + 3].x` 670, the symbol directly 1375, swapping the
two increments 50, swapping the two declarations 20, a walking `MenuPos *` 860, `s16 *` user pointers stepped as bivs
515-525, a per-iteration `&icon[i + 3]` pointer 835 (cse merged them), the constant in the load's displacement
(`*(s16 *)(bytes + i * 4 + 12)`, `move s2,s1`) 610, other mixes 670-910, an `(x, y)` offset pair 2946, one shared offset
720, pointer pairs 3361. Prove-chain found no improving family on the saved best.

What is controlled evidence and what is one function:

Each step was measured alone and in combination on this one function (the ablations above), and the mechanisms were
read in the compiler's own sched.c and loop.c; the families' unit tests reproduce the rewrites. How often other GCC 2.7.2
functions need them is not measured yet.
