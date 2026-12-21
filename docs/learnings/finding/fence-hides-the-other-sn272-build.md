---
title: A one-shot fence hides which SN 2.7.2 build made a function (30 under both, exact without it under 0006)
kind: finding
compiler: SN GCC 2.7.2 (sn-n64-272-0006) -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:

A 64-instruction N64 setter (compare a cached pointer and byte, store both, two calls in each of two arms). The project
default is `sn-n64-272-0004 -G0 -mips3 -O2 -mgas -meb -mhard-float`; 60 other functions of the project have
`sn-n64-272-0006` with the same flags as their own profile. The saved best was 30, six register rows: the address of the
first global in `$a0` and the byte parameter's copy in `$a2`, the target the other way round.

The source change, and the measured result before and after (scores, the judge used):

| source | 0004 | 0006 |
| --- | --- | --- |
| saved best, `do { G = arg0; } while (0);` | 30 | 30 |
| the store unfenced, `G = arg0;` | 120 | 0 |

Unfenced, both builds allocate the target's registers; the 0004 build then moves the first `lui; lw` above the stack
adjustment (order rows only). The `sched2` dumps show why: backwards from the first branch, 0004 holds the load back one
cycle more than 0006 does ("blocking insn 17" at T-4, and again at T-6), so the prologue's insns are placed after it and
the load ends up first. The fence weighs the address pseudo one reference more, which gives it `$a0`; the load then
depends on `move $s0, $a0` and stays below the prologue. It repaired the order with the wrong registers.

So: when dropping a fence turns register rows into order rows around a load, judge the unfenced C under the sibling
SN 2.7.2 builds (0004, 0006) before any more spellings. The profile probe judged the saved C and the machine draft under
the project's other profiles, never the saved C without its fences; it now judges that too
(`app/profile_probe.py`, `plain_form`: decomprepair `scaffold_strip.plain`). The library already has the edit
(`explicit_loop_backedge` and the fence families), and a Deep Permuter repair chain under 0006 would reach it.

Failed experiments that would otherwise be repeated:

Under the saved profile: 60 attempts and 146 automatic trials of the same C (a local for the pointer read 120 to 180,
the conditions swapped 995 to 1055, a word parameter 125). Unfenced C under `sn-n64-272-0001` 1260, `sn-n64-281` 160,
`gcc-2.7.2-kmc` 2034, and `-G8` under any build 620 or worse.

What is controlled evidence and what is one function:

One function. The table and the scheduler dumps are controlled (one edit, one compiler build changed at a time). SN's
compiler source is not public: that the two builds differ in the load's hazard cycles is read from the dumps.
