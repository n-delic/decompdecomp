---
title: A table read in a loop's $a2, copied to $a0 for a call, is the later accumulator; a masked call result split v = f(); v &= M wins $t0 over the loop bound (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function looked like: a 101-instruction N64 password check. It clears a byte buffer in a counted loop,
then walks a string, maps each character through a byte table (0xFF = invalid) and appends five bits per character
with a call, then compares a masked checksum call's result with bits read back in a second counted loop. The saved
best (170) was m2c's shape: one variable `a2` for the table read *and* the masked result, a `volatile u64 scratch`
for the frame, a parameter copy `s0 = arg0` walked by `c = *s0`, guarded `do { } while` loops with their own counters.

The source change and measurements (fast_judge, confirmed by the app's judge, which recorded 0):
- The target keeps the table read in `$a2` and copies it to `$a0` for the call (`addu $a0, $a2, $zero`), and the
  checksum loop's accumulator is `$a2` too: the table read was written into the accumulator (`acc = T[*str++];`),
  one variable for two disjoint webs (`acc = 0;` starts the checksum loop). Alone 15 -> 20.
- The masked result sits in `$t0`, ahead of loop.c's copy of the bound (`move $t1, $a0`). Written
  `check = f() & M;` it has 2 refs over 18 insns (global.c priority 0.11) and loses `$t0` to the bound copy (0.20,
  explain_regs.py); `check = f(); check &= M;` and `if (check != acc)` give it the register. Alone 15 -> 20;
  with the accumulator edit 0 (without the compare swap 5).
- Chain from the saved best: `do_while_to_for` on the clear loop (tie, 170) with `parameter_copy_drop` (alone 240)
  together 45; the second loop counting with the first loop's counter (`disjoint_local_merge`) 20; the counter
  initialised before the copy and the accumulator (`i = 0; pos = G; acc = 0;`, rule `literal_init_pair_swap`) 15;
  the two edits above 0. The scratch local can stay; the final source has none: both loops as `for`
  (pre-test `for` loops give the 0x28 frame) and the failure code written in each arm (cross-jumping merges the
  two copies into the one block at the end; one `goto fail` block scheduled `move $v0, $zero` before the `subu`, 60).

Failed experiments that would otherwise be repeated: the index temp typed `u8`, `u16` or `s32`, or wrapped in
`do { } while (0)` (all 295 from the clean rewrite: the tie to `$a0` stays); `check` typed `u16` (180) or computed
in a `do { } while (0)` (635); the mask computed first (`check = M; check &= f();`, 1360); the bound in a local (no
change); `idx == 0xFF || f(idx, 5) == 0` in one test (the failure block is laid out in the loop, 1120).

What is controlled evidence and what is one function: one function. The rule (decomp-repair #4100) was checked on
the C before its step (10 -> 0) and on the matched C (no child). `compound_operand_split` does not fire here: it
declines on any `volatile` in the function and refuses a call operand; that and the web rename are repair request
1797905027-37a7.
