---
title: A kept comparison's operand cast to s16 gives its load a temporary (KMC GCC 2.7.2)
kind: function
compiler: KMC GCC 2.7.2 -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags:

A 341-instruction N64 racer-setup loop (KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2`). It clears two records per slot
with byte loops, fills them from 7-byte tables, and keeps a 0/1 voice index across a call:
`v = rec->b != lead[0].c;` (an `s8` member against a `u8` one), then `gVoice[v] = ..; restartVoice(v); .. = gVoice[v];`.
The target's code is `lb $v0; lbu $a0; xor $v0, $v0, $a0; sltu $s1, $zero, $v0`: both operands are in temporaries, and
only the `sltu` writes the saved register.

The source change, and the measured result before and after (scores, the judge used):

- The m2c draft had been searched 46 times and stood at 14787. A typed rewrite from the target scored 2695 at its first
  compile. It used records like the matched sibling's: the 0x8B4-byte state and the 0x2C8-byte record, the scene-slot
  symbol written as `gRacerStates[n++].slot`, the 7-byte tables as `T[i][0]`, and the clears as
  `do { *p++ = 0; } while (p < (u8 *) (rec + 1));`.
- Then these edits, judged together: the second loop written as the sibling's state pointer, the chained float stores
  in the other order (`a->x = a->y = v;` stores `y` first), the maximum as `(x > y) ? x : y`, the state pointer set
  before the record pointer, and the 0x841 read placed before the constant stores in both blocks (the scheduler moves
  stores to known-distinct offsets past each other, not loads past stores). Score 105, one extra `move $s1, $v0`.
- The last edit was `s32 v;` with `v = rec->b != (s16) lead[0].c;`, which gave 0. The app's judge confirmed the match.

Why: in expr.c, `do_store_flag` passes the assignment's register as the subtarget for the first operand whenever
`GET_MODE (subtarget) == operand_mode`. So with an `s32` local and an SImode comparison, the `lb` lands in `$s1` and
the `xor` reads it (`xor $v0, $s1, $v0`): 880. When both operands are signed and narrow (`s8` against `(s16) u8`),
`shorten_compare` makes the comparison HImode, the modes differ and the operand gets a temporary. A `u8` local gets its
value through a truncating copy, so the `sltu` goes to a temporary and is then moved: 105.

Failed experiments that would otherwise be repeated:

- Local types `u8`, `s16`, `u16`, `s8` and `u32`. Spellings `(a ^ b) != 0`, `!!(a - b)`, `(a != b) & 1`, `? 1 : 0` and
  `? 0 : 1`, and `(u8)`/`(s16)` around the whole comparison. All were 105, 220 or 320. The u8 spellings compiled to
  identical instructions.
- The `(s16)` cast on the `s8` operand instead of the `u8` one keeps the comparison in SImode, so it doesn't help.
- prove_chain `--families all` from 105 found nothing within its first 400 children.

What is controlled evidence and what is one function:

The register mechanism is read from the compiler source and shown by the three judged variants of one statement
(105, 880, 0). The rest is one function. The repair is decomp-repair rule `store_flag_compare_short_operand` (#4815),
whose child is 0 from both the 105 and the 880 sources.
