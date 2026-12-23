---
title: A loop's failure run kept at the end of the earlier if arm (KMC GCC 2.7.2)
kind: function
compiler: KMC GCC 2.7.2 -O2 -g
evidence: verified
date: 2026-12-23
---

A 135-instruction N64 start-up routine: clear a flag in each record of a callback table (a `for` over a record of two
function pointers and a flag), a chain of start checks, then call every record's initialiser. `gcc-2.7.2-kmc -G0
-mips3 -mgp32 -mfp32 -O2 -g` (`-g` for the `nop` after `jal` and `mtc1`). In the target the loop's failure run
(`jal; li $s2, 1; j end`) stands before the loop, after the previous `if` arm, and both earlier failure tests are
`beql` to the end with `li $s2, 1` in the slot.

Source change, scored by the app's judge: a typed record array and `for` loops, 3209 -> 680; `-g`, 400; the second
check written positively (`if (ok()) { ... } else { failed = 1; }`), 250, but the loop's `{ failed = 1; f(); break; }`
then moves past the last `else` arm; that run written at the end of the earlier `if` arm (`goto done; label: ...`,
the loop `goto label;`), 0. decomp-repair rule `loop_exit_run_into_earlier_arm`.

Failed: every negated or early-`goto` spelling of the second check (`bnez; nop; j`, 400), `||` and comma conditions,
`goto done` for `break` (250), static inline helpers for the chain (over 2000), and `prove_chain --families all` from
250 (350 children, none better).

One function: not a general rule about where loop.c puts an exit run.
