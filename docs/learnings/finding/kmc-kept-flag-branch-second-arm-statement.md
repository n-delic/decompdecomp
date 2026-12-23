---
title: A flag branch the target keeps (slti; beqz; move $r, $zero; addiu $r, $zero, 1) needs a second statement in each arm
kind: finding
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-23
families: flag_branch_join_statement_arms
---

What the function (or case) looked like and the exact compiler and flags:

A 627-instruction N64 race-setup state handler, KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2` (the function's own
profile, unchanged). Inside a 42-slot ring loop, a side flag is chosen from the counter and the slot's position read
right after it:

    slti  $v0, $s1, 0x15
    beqz  $v0, .L1
    move  $t2, $zero        # delay slot
    addiu $t2, $zero, 1
    .L1:
    lw    $v1, 0x0($s0)     # the slot's pos, through a pointer of its own stepped by 8

Every spelling of `side = 0; if (j < 21) side = 1;`, `side = (j < 21) ? 1 : 0;`, `if/else`, `side++`, a block-local
initialiser, types `s8`/`u8`/`s16`/`u16`/`s32` compiled to a single `slti $a1, $s1, 0x15`.

The rule: jump.c's first pass (BRANCH_COST is 2 for R4000) turns `x = a; if (c) x = b;` into a store-flag whenever
`reg_set_last` finds `x = a` in the block (it scans back past jumps, stopping only at a label) and the `then` arm is
that one set; an `if/else` with one set per arm is first rewritten into that form. It does not when the arm has a
second insn. The final jump pass (`jump_optimize (insns, 1, 1, 0)`, after reload) then cross-jumps identical tails of
the two arms, and reorg moves the else arm's constant set into the branch's delay slot (safe: the fall-through sets the
register again), which is exactly the target.

The source change, and the measured result before and after (scores, the judge used):

    if (j < 21) {
        side = 1;
        k = ring[j].pos;
    } else {
        side = 0;
        k = ring[j].pos;
    }

App judge (fast_judge, confirmed by compile_and_diff): 2231 -> 495. The two textual reads of `ring[j].pos` also
made loop.c reduce that address to its own stepped pointer (`lw $v1, 0x0($s0)`, the target's extra `$fp` save), which a
single read into a local never did. The remaining rows were the flag's register: as `s16` it took `$a1` (it is passed as
the second argument); declared `s32` it landed in `$t2`: 0. Writing the read first in each arm (`k = ...; side = 1;`)
gave 1000.

Failed experiments that would otherwise be repeated:

- `-mcpu=r4600` (BRANCH_COST 1, which would skip the store-flag): 6542, the scheduler's costs differ; `vr4300`/`r4300`
  are not accepted by this cc1.
- A dead second statement in the arm (`n = 5;` never read): no effect, jump.c deletes sets of unused pseudos first.
- Reading the slot inline at each use with the stores to the argument array spelled `*(pos + n)`: the reads are still
  reloaded after each store (3815).

What is controlled evidence and what is one function:

One function (verified: the judge accepted exact bytes). The jump.c and reorg mechanism is read from GCC 2.7.2's
source (`jump.c` store-flag case, `rtlanal.c` `reg_set_last`), not isolated on a small test. decomp-repair rule
`flag_branch_join_statement_arms` (#5005) makes both edits in one child from the plain form, gated on the kept branch in
the target.
