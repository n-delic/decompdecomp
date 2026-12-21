---
title: Fenced arms that store one symbol each are plain stores under SN build 0006 at -O2 (1800 -> 0)
kind: function
compiler: sn-n64-272-0006 -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: verified
date: 2026-12-21
---

A 62-instruction N64 function that checks the controller pak and picks a data set: three arms each store one symbol to
a global and set two flag bits, a fourth sets a byte and calls a helper. Its saved best, 1800 after 52 attempts, was
tuned under `sn-n64-272-0004 -O1`: gotos, a `void *p` set per arm and stored through a one-shot fence
(`p = SYM; { void *q; do { q = p; } while (0); G = q; }`), two stale call arguments, and the byte stored after the call.

What tells the profile: every arm loads the flags (`lui $a0; lhu $v1`) before the shared `sw`/`ori`/`sh` tail, so the tail
was merged after the scheduler mixed the two statements. At -O1 each arm keeps its statements in order and only the
last statement is shared, whatever the C.

Edits from the saved best (scores under 0006 -O2, where the best itself is 2870):

| edit | score |
| --- | --- |
| `G = SYM;` in every arm, no pointer local or fence | 710 |
| + the byte stored before the call (the target has it in the `jal`'s slot) | 415 |
| + no arguments to a callee whose matched C takes none | 0 |

The same end source is 280 under 0004 -O2 and 1150 at -O1 under both builds. A plain rewrite (`if (r == 3 || r == 4 ||
r == 6 || r == 0xA) ... else if`) is exact too, as an independent first try.

Two marks that separate the builds at -O2, measured on these sources:
- `r == 3 || r == 4 || r == 6` in one condition: 0006 keeps a branch per test (`sltiu; bnez; li 6; beq`), 0004 computes
  `sltiu; xori; sltiu; or` and branches once (1045). Separate `if (...) goto` tests keep the branches under both.
- `G = SYM; H |= 0xA;`: 0006 keeps the symbol's `lui` ahead of the flags' `lui; lhu`, 0004 moves the flags' load up (the
  280 above is only that).

decomp-repair: `pointer_fence_store_direct` and `call_slot_store_before_call` (rules, decomp-repair #3905), then the existing
`target_call_arity`, reach 0 from the saved best under 0006 -O2.
