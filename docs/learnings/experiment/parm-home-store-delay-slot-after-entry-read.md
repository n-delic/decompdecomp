---
title: The parameter home store in the delay slot of the entry read's branch: not reached from C
kind: experiment
compiler: SN64 GCC 2.8.1 -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64
evidence: observation
date: 2026-12-09
---

What the function (or case) looked like and the exact compiler and flags:

The same scanf worker. Its entry is `lbu s1,0(s3); addiu s3,s3,1; beqz s1,...; sw a2,0x128(sp)` (the third
parameter's home store in the branch's delay slot). Ours keeps `sw a2,0x128(sp)` before the `lbu` and fills the slot
with the `addiu`. That is the only difference left at 120.

The source change, and the measured result before and after (scores, the judge used):

None found. The store is reload's spill of the parameter's pseudo at the parameter copy, which sched1 never moves
(the leading parameter copies of block 0 are skipped before reload), and in sched2 the `lbu` truly depends on it
(a QImode load through a register against an `sp`-based store: `memrefs_conflict_p` says they may overlap, and the
in-struct exemption excludes QImode). Reorg cannot move the store past the load either (both are `memory`).

Failed experiments that would otherwise be repeated:

- The entry read without its `do { } while (0)` fence, or with only the ternary fenced: the store still comes first,
  and without the fence the allocation priorities change (6495).
- `void ***const args`, `register` parameters, a local copy of `args` (3898), `input[0]`/`(input++)[0]` for the read,
  reordering `charsRead = assigned = 0`: no change.

What is controlled evidence and what is one function:

One function; the dependency read from the sched2 dump's LOG_LINKS of the entry `lbu` (it lists the store).
Whatever source the target came from, it is not one of these.
