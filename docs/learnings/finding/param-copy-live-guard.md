---
title: A parameter copied into a scratch register needs the parameter kept live by a dead guarded store
kind: finding
compiler: SN64 GCC 2.7.2 (sn-n64-272-0001-as0004) -G0 -mips3 -O1 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-07
---

What the function (or case) looked like and the exact compiler and flags:

A 50-instruction N64 sound-slot setter, `f(s16 slot, s32 pitch)`: if the slot is not -1 and its enabled byte is set,
it divides `(s16)(pitch - base[slot] << 7)` by a double, passes it to a call and stores it. The project's KMC profile
scored 250 at best; the compiler map named SN64 GCC 2.7.2 (`sn-n64-272-0001-as0004 -G0 -mips3 -O1 -mgas -meb
-mhard-float`), where the saved best scored 25-30. Two things in the target no plain source produced:
- `addu $v1, $a1, $zero` in the delay slot of the first test (`beq $a0, $v0, end`), with `$v1` read later by the
  `subu`: every source left the parameter in `$a1` (a local `x = arg1;` anywhere compiled to nothing).
- `move $s0, $a0` at entry and `sll $s0,$s0,16; sra $s0,$s0,16` after the second test: the body re-extends the s16
  parameter from its own register. `if (slot != -1 && en[slot])` (and nested `if`s, or `return`s) reused the first
  test's extension (660); m2c's `byte = 0; if (slot != -1) byte = en[slot]; if (byte)` had the re-extension but sent
  the -1 test to the second test, not the epilogue (30).

Why (read in the compiler source, `sn64-gcc-2.7.2-source`):
- The copy: global.c's copy loop in `global_conflicts` merges a copy's hard-register preferences with its source's
  when the source dies in the copy and the two don't conflict, so `x = arg1` takes `$a1`. A use of the parameter after
  the copy stops that: `if (arg1 > 0) temp_fs0 = 1;` with `temp_fs0` assigned again before it is read is deleted by
  flow as a dead store, but its branch (reading `arg1`) is still there at allocation time, so the parameter is live
  across the copy, the local has no preference and takes the lowest free register (`$v1`; `$v0` holds the -1). jump2
  then removes the branch to `.+1` ("jumps to .+1 left by dead-store-elimination", toplev.c) and no code is left.
- The re-extension: `NOTE_INSN_LOOP_END` ends cse's extended basic block (`cse_end_of_basic_block`), so the exits as
  `return`s inside `do { } while (0)` stop cse reusing the extension in the body while both tests still branch to
  the epilogue. A `break` out of the loop instead of `return` gave 660 again.

The source change, and the measured result before and after (scores, the judge used):

`fast_judge.py` with `--toolchain sn-n64-272-0001-as0004 --replace-flags='-G0 -mips3 -O1 -mgas -meb -mhard-float'`,
then the app's `compiler_experiments` trial (EXACT) applied with `suggest(trial_id)`:
- `if (arg0 != -1 && slotFadeEnabled[arg0] != 0) { body }`: 660
- the tests as `do { if (arg0 == -1) return; if (slotFadeEnabled[arg0] == 0) return; } while (0); body`: 205
- plus `x = arg1;` before the loop and `x` in the body: 205 (the copy coalesces)
- plus `if (arg1 > 0) temp_fs0 = 1;` after the loop: 0. The guard without the loop: 205; the copy placed inside the
  loop instead of before it: 160; the guard storing `temp2` instead of `temp_fs0`: 40; guarding on `x`: 205.

decomp-repair `param_copy_live_guard` writes all three together from an `if (A && B) { body }` (or nested `if`s)
when the target copies an argument register into another caller-saved register.

Failed experiments that would otherwise be repeated:

All at 205-1335: the copy local declared s16, u32 or a pointer; the subtraction spelled four ways; `arg1 -= ...` in
place; an s16 `arg1` (the prototype changed in a preprocessed copy: an extension or `lhu`); a K&R definition; an
inline helper for the body or the test; identical-arm `if (arg1 ...) { body } else { body }` (2165: not merged at
-O1); returning the call's result; `-fcse-follow-jumps`, `-frerun-cse-after-loop`, `-fthread-jumps` and the other -O2
flags on SN; SN 0004/0006/970404/2.8.1 and KMC (KMC splits the addresses itself: `lui $v0`, not `lui $at`).

What is controlled evidence and what is one function:

One function. The guard and the loop are scaffolding (a dead store and a fence); the match relies on both.
