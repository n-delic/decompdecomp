---
title: A switch whose out-of-range test branches straight to the epilogue has no return after it; a chained store repeats its value (SN GCC 2.7.2, 20125 -> 0)
kind: function
compiler: sn-n64-272-0006 -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: verified
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:

A 479-instruction N64 game-phase dispatcher: a seven-entry jump table on a state word (`sltiu $v0, $v1, 7; beqz $v0,
<epilogue>`), arms that set phase globals and return 0 or 1, and a `case 0` that runs a four-way switch on a second
counter (`beq 1`, `slti 2`, `beq 2`, `beq 3`) whose arms fill a four-entry `s16` scene table from `guRandom() % 8`.
The address range was saved under `sn-n64-272-0004`. Every earlier attempt, the m2c draft and a sweep included,
stayed far away (18415 at best).

The source change, and the measured result before and after (scores, the judge used):

`fast_judge.py` with `--toolchain sn-n64-272-0006`; the app's exact trial then confirmed it and the profile was applied.

- A plain rewrite from the target, not from the draft (outer `switch` with every case returning; the inner one as a
  `switch` with `case 0:` beside `default:`, written first because its block comes first): 13995. With `default` first
  rather than last: 2685. `case 0: default:` is what gives `slti $v0, $v1, 2` in the compare tree.
- No `return 0;` after the outer switch: 1520. The out-of-range branch goes to the epilogue with `$v0` still holding
  the `sltiu` result, 0, so the original fell off the end there. With the return, GCC keeps a `move $v0,$zero` block at
  the end, and two identical case tails cross-jump the wrong way: the later case jumps into the earlier one.
- The byte mask in the random-pick loop declared `s32` (`narrow_widening`): 1320.
- `T[0] = G = r % 8;` written `G = r % 8; T[0] = r % 8;`: 240. `G = r % 8; T[0] = G;` gives 845 and the chain 1320. The
  table's address is then built after the first store, as in the target.
- `T[0] = (s32)guRandom() % 8;` staged through a local, `r = ...; T[0] = r;`: 5.
- `count = 0;` moved from before an `if`/`else` to the head of the else arm, the only one that uses it: 0. The loop's
  `i = 0` then copies the register that holds `count` (`move $s0, $s3`).

`sn-n64-272-0004` gives 3390 for the exact source: the build is the difference, not the spelling.

Failed experiments that would otherwise be repeated:

- The two shared case tails (cases 1 and 2) written once with a `goto` and an index local: 3590, worse than writing both.
- Byte-mask variants (`u8 bit`, `(u8)(mask & bit)`) all score the same as `s32 mask`.

What is controlled evidence and what is one function:

One function. decomp-repair#3972 adds `switch_exit_return_fall_off`, `chained_store_repeat_value` and
`const_init_into_else_arm`; each rule's child on the C before its step is that step's source. Staging a call's value in
a local before an array store is repair request 1797891998-65e9.
