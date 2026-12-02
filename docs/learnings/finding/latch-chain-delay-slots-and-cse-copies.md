---
title: latch chain delay slots and cse copies
kind: finding
compiler: SN64 GCC 2.8.1 (cc1n64), -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp32
evidence: verified
date: 2026-12-02
---

What the function (or case) looked like and the exact compiler and flags:

A 2011-instruction N64 player update: per-player input latches written as `else if` chains on a byte field
(`if (t == 0) { if (pressed()) { if (G0 == 0) { G0 = 1; v = 1; } } else G0 = 0; } else if (t == 1) ...`), sound
arms that share a `stopSoundEffect(x)` call, and turn/particle code. SN GCC 2.8.1 with the flags above (the
function's per-function `-mfp32` profile). Scores from the app's standalone judge (fast_judge.py), every step also
submitted through `compile_and_diff`.

The source change, and the measured result before and after (scores, the judge used):

- Arms 1-3 of a latch chain keep `move $s0,$zero` in their `bnez` delay slots, though the code before the chain
  zeroed `v`: the chain's second arm behind a label, `else { chain: if (t == 1) ... }`, with a dead back edge
  after the chain (`do { k = 0; } while (0); if (k) goto chain;`), and the tested byte local widened to `s32`
  (the label also forgets it was zero-extended): 2985 -> 2325; the third arm's stores in the target's order: 2055.
  decomp-repair `else_if_chain_label`.
- Arm 0's `bnez` delay slot held the join's stolen `li $s1,1` (ours) instead of its own `li $v0,1` (target): the
  latch `if (G0 == 0) { G0 = 1; v = 1; }` in `do { } while (0)`: 2055 -> 1965. reorg.c `mostly_true_jump` returns
  -1 for a jump to a label outside a loop (LABEL_OUTSIDE_LOOP_P), so `fill_eager_delay_slots` tries the
  fall-through first. decomp-repair `latch_exit_fence`. (Hypothesis from the reorg.c source; measured once.)
- Two identical `0x64 = 0; if (two == 0) { a0 = 4; goto shared; }` arms were cross-jumped into one; the target keeps
  two. Each arm calling `stopSoundEffect(4)` itself (the calls are then cross-jumped into the shared `jal`, and the
  label that creates is new in that jump pass, so the two arms are not merged with each other): 1965 -> 1655.
- m2c's `(0 != 0) || ...` was a copy `s1 = s0` of a zero local tested first: 1655 -> 1510.
- m2c's `sp1E = t; t = sp1E;` without the read-back: 1510 -> 1275 (frame 0x70 -> 0x68). decomp-repair
  `stack_reload_alias`.
- A field compared twice in one `||`/`&&` condition (`x->k != 0x1C2 || ...) && (... || x->k == 0x1F4)`): the
  target reloads it for the second compare. The condition as ifs with a label before that compare and a dead back
  edge after the `if`/`else`, the shared `else` reached by `goto`: 1275 -> 1090.
- `v = x << 0x10` used as `v >> 0x11` and `v >> 0x10` written `v = (s16) x`: 810 -> 610 (decomp-repair
  `shift16_short_local`); a read-modify-write through its own pointer local, `wc = *wp; D = 1; *wp = wc - 1;`
  (the target loads before the unrelated store): 480 -> 350; a `vectorLength` argument re-read from the field just
  stored instead of the stored temp: 350 -> 185; `v = 0;` moved below the join label it preceded: 185 -> 165
  (decomp-repair `label_assignment_sink`); a local for `var & 0xFF` used in the compares and in the store: 165 ->
  115; `t = E; F -= t;` as `F -= E;`: 115 -> 105 (`compound_temp_inline`); m2c's byte-offset table read as a
  pointer local set at the head of the block and indexed: 105 -> 45 (`table_pointer_local`).

Failed experiments that would otherwise be repeated:

The dead back edge on each arm 1-3 separately (3210, 2925, 3600; all three 3675): the label after the compare also
forgets the compare constant, so the stores use `li $v0,1` instead of `$s1`. Labelling only the chain head is what
works. Every typed form of the table read without the pointer local (`((s32 *)T)[i]`, `T + i * 4`) gave 330.

The last rows (45) are a register choice: the target computes the `absS32` argument in `$a0` and copies it to `$s3`
in the call's delay slot (`p = e; y = p; a0 = p`), ours computes it in a saved register. cse.c's copy swap
(`(set REG0 REG1)` after REG1's setter, when REG0 is the class's canonical register) and `make_regs_eqv` (the
longer-lived pseudo becomes canonical only when it lives beyond the cse block) turn every spelling of that copy
into ours, except one: when the argument's variable is assigned again later in the function (a reused temporary),
its last use is later than the copy's, the copy survives, and the code is the target's (`sra $a0; move $s2,$a0`).
The allocation order of the three saved registers then still differs (80), so it is not yet the match.

What is controlled evidence and what is one function:

One function; each step measured alone on the previous best with the app's judge. The cse and reorg explanations
are read from the pinned gcc-2.8.1-pm-source (cse.c, reorg.c); the reorg one is a hypothesis.
