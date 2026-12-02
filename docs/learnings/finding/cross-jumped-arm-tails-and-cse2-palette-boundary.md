---
title: cross jumped arm tails and cse2 palette boundary
kind: finding
compiler: SN GCC 2.8.1 (sn-n64-281), -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64
evidence: observation
date: 2026-12-02
---

What the function (or case) looked like and the exact compiler and flags:

A 1,006-instruction N64 asset loader (find a texture by name, DMA and decompress it, fill a 24-byte table entry,
optionally load a mask), SN GCC 2.8.1 with the flags above, judged by the app (`fast_judge.py`, the same score as
`compile_and_diff`).

The source change, and the measured result before and after (scores, the judge used):

- Cross-jumping (jump2) merged code the source wrote twice. Two shapes, each now a decomp-repair family
  (`cross_jump_tail_copy`, decomp-repair #2500; `prove_chain` from 1240 reaches 860 then 800):
  - `if (c) { e.has = 1; } else { e.has = 0; } e.mask = 0;` -> the `e.mask = 0;` written in both arms: 1180 -> 800.
    The target reused the arm's `%hi`/base registers after the "join", which only the merged copies explain.
  - Two arms sharing a block through `goto` (`memcpy(buf, prefix, 11); goto L; ... L: append(buf, ...)`) -> each arm
    with its own `memcpy` and calls, and the pointer local holding `(u8 *)&buf` written as the address: 1240 -> 1180.
    The two block moves used different scratch registers (`$t1..` vs `$t5..`) in the target, so they were two copies.
- A byte swap written as one expression, `((SWAP16(x) << 16) + SWAP16(x >> 16))` with
  `SWAP16(x) = (((x) & 0xFF) << 8) + (((x) & 0xFF00) >> 8)`, instead of a temporary per half: 1675 -> 1540; the same
  swap of a signed temporary needs `(u32)x >> 16` (else `sra`): 1540 -> 1340.
- A name search written as `for (; i < count; i++) if (strCompare(table[i].name, s) == 0) ...` instead of a guarded
  pointer-walk `do`/`while` (loop.c's giv and the hoisted `%hi(count)` copy order): 1300 -> 1240.
- `s32 ch = *p; if ((u8)ch == '.') { *p++ = 'A'; *p = '.'; break; }` for the second name loop (the target compares an
  `andi` copy and subtracts from the raw byte): 800 -> 775.

Unsolved, with the evidence: the palette `if` after `swapNibbles(...); D += n;` in the else arm. The target
recomputes `%hi(count)` and `&table` in both palette arms; ours reuses the callee-saved copies from the arm's start.
cse1 is stopped by a `do { } while (0)` fence (NOTE_INSN_LOOP_END), cse2 is not (it ignores loop notes). Judged with
`--flags=-fno-rerun-cse-after-loop` the palette rows become exact (775 -> 355), but the name-search loop then loses the
`move $s2,$a0` copy that only cse2 makes, so cse2 ran in the original. A join before the palette (`if (sp1410 != 0)
{ palette }` after the if/else) also makes the palette exact, at the cost of a test the target does not have (476).
cse.c's limits explain both: `cse_end_of_basic_block` follows a jump only while the path holds fewer than
PATHLENGTH-1 = 9 branches; our cse2 extended block restarts at the copyBytes label with an empty path, so the
`sp1410 == 0` jump into the else arm is followed and the palette is merged. A target block that began further up with
a full path would leave the else arm a cse2 block of its own (hypothesis, not yet reproduced).

Failed experiments that would otherwise be repeated:

Palette: `?:` (3705), inverted `if` (2655), `switch` (no change), `goto` labels (no change), the palette inside its own
`do { } while (0)` (loop.c moves the arm: 2290), a flag local tested after the join (not threaded: 1940), `sp1410 == 1`
re-test (1390), the DFFC fence moved around swapNibbles (1075). The arm's `D += n` registers (`$v0/$v1/$a0` in the
target, `$a0/$v0/$v1` ours) did not move with `D = D + n`, `n + D`, a temporary, a pointer, or fences.

What is controlled evidence and what is one function:

One function. The cross-jumping rule is GCC's own (jump.c, `-fcross-jumping` in jump2); the cse limits are read from
the pinned gcc-2.8.1-pm-source `cse.c`. The palette explanation is a hypothesis.
