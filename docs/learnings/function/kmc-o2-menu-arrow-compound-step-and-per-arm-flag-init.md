---
title: KMC GCC 2.7.2 -O2 menu arrow: a conditional constant step as a compound assignment, and the flag's zero at the head of each arm
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 249-instruction menu-arrow update of an N64 racing game (gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2, the function's
own profile). It places an arrow actor from a `u32` flags word (`count = flags >> 7`, `kind = flags & 7`), moves its
texture window when a menu moved, writes `(count << 7) | kind` back, refreshes it, and passes a hide flag decided by a
long test over the menu's globals, with one chain for down arrows (`kind >= 3`) and one for up arrows. The saved best was
m2c's goto draft at 6870. A typed rewrite from the target scored 2093 on its first compile.

The source change, and the measured result before and after (scores, the judge used):

All scores are from the app's judge (fast_judge, then `compile_and_diff`: matched).
- `(nextMenuState != 0xE) ? 0x58 : 0x23` (the first arm is the fall-through, `beq ..; j; li 0x58`), the `y` field re-read
  rather than kept in a local, and `s32 pad[2];` for the 8 bytes of frame the target has above the outgoing arguments: 2093 -> 1865.
- The arm `a->y -= (nextMenuState == 0xE) ? 7 : 0x18;` where the target reads the stored halfword back as
  `sll $v0, $v1, 16; sra $a0, $v0, 16` inside the arm and adds each constant to it. m2c's `v = t - 0x18; if (C) { v = t - 7; } M = v;`,
  `M = C ? M - 7 : M - 0x18;` and `s16 y = M; ...` all compiled to identical instructions, with no extension and with the
  constants folded into the stored sum: 1865 -> 830 (both arms). On the saved m2c draft alone: 6870 -> 6135.
- `hide = 0;` at the head of each arm of `if (kind >= 3) { .. } else { .. }`, not once before it: the target sets `$a1` to 0 in
  each arm's first branch's delay slot (`beq $v1, $v0, L; move $a1, $zero`); with the single assignment the first test becomes
  `beql ..; addiu $a1, $zero, 1`: 830 -> 310 alone.
- `(s16) a->h >> 1` held in one local for the two stores that use it (the target computes it once): 830 -> 520 alone; with the
  previous edit 0.
- The flag as one `if (A || B || ...) hide = 1;` per arm, the arms' common tests written twice: m2c drew one ladder with gotos
  into blocks the compiler's cross-jumping shared between the arms. On the m2c draft: 6135 -> 3175, then the zero in each
  arm 2655.

Failed experiments that would otherwise be repeated:

- Without `s32 pad[2]` the frame is 0x20 instead of 0x28: 8.
- Respelling the `y` arm as `s16 y = a->y;` plus an if/else, or as a ternary over `a->y`, changes nothing (three spellings,
  identical instructions); only the compound `-=` gives the target's extension.

What is controlled evidence and what is one function:

One function, matched (0 in the app). Each edit was measured alone and together on the same source and profile. The
compound-step and zero-in-each-arm shapes are now decomp-repair rules (`conditional_constant_step_compound`,
`constant_init_into_both_arms`, decomp-repair #4675), checked by running their children through the judge. The ladder
rewrite is on the repair list (1797976508-9c06). Why `-=` keeps the extension (the compound assignment's read of the
narrow member is expanded as its own sign-extended value) is a hypothesis, not checked in the compiler's source.
