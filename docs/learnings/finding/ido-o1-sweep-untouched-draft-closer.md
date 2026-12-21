---
title: "IDO -O1: a saved best tuned at the wrong level is a worse start than the untouched draft, and C written from the assembly usually closes it"
kind: finding
compiler: ido-7.1 -g3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: verified
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:

An N64 game whose open functions had been tuned at another level. A sweep of the 109 whose saved best was 1001 to 2500
(up to 736 instructions). The target says the level before any score does:

- a stack home for every local and a `lw` of it at each use: `-O1`;
- a `nop` right after a load, outside a branch slot: `-mips1`;
- a call's constants and stores in the order of the source lines: `-g3`.

The source change, and the measured result before and after (scores, the judge used):

- Judged at that profile, the untouched m2c draft was closer than the saved best on 44 of 109. The saved best often
  scores far worse there (its temporaries were tuned for the other level) and is still not a reason to change profile.
- 106 of 109 were exact (the app's judge). Most of the hard ones were not reached by repairing either start: the body
  was written again from the assembly, one source line per statement, with no temporaries. What decided the last rows:
  - `T[i].field` on a declared record array at each use, never a pointer kept in a temp;
  - a test whose value the body loads again was a guard, `if (!A) return;` (the label after it forces the reload);
  - `x++; if (x >= K)` on the field itself, `for` for every counted loop, `switch` for a value kept in `$s0`;
  - operand order: `a != b` and `f(x) * y` load the left side first. Writing `local[i] != D[i]` the other way round was
    378 register rows (1890 -> 0) with every instruction already right;
  - an unused word between two stack homes is an unused local (`s32 pad[2]`, 1387 -> 0).
- Four were exact only with `ido-5.3`. The tells: a word copied through `$at` (`lw $at; sw $at`), and the old value of a
  post-increment kept in a register of its own (`sltu $t; move $s0,$t`).

Failed experiments that would otherwise be repeated:

- **Read a too-large frame by where `$ra` and `$s0` are saved.** Locals are above them, the argument area is below. A
  548-instruction state machine was right except for a frame of 0x48 where ours was 0x28, with `$s0`/`$ra` at 0x38/0x3c:
  the extra 0x20 is argument area, so no unused local can make it. No call stores a stack argument and no callee that
  could be read takes one, so the call that sized it was never emitted. An invented unreachable 12-argument call gives 0;
  it was not recorded, and the function stays at 14.
- A 322-instruction function with identical code stays at 1 because its overlay's inferred RAM base is wrong and the judge
  reads another overlay's bytes for its jump table. Check: the bank's own `jal` targets land on none of its prologues as
  placed, and on five after one common shift.

What is controlled evidence and what is one function:

One game, one sweep. The 44 of 109 is a count at one profile. Each exact result was judged and recorded by the app; the
edits listed are what the last differing rows needed in those functions, not separate controlled tests.
