---
title: a clear loop that counts up where ours counts down has a volatile store
kind: finding
compiler: sn-n64-272-0006 -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: verified
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags: a 324-instruction N64 audio initialiser
(the SDK's audio manager set-up: heap, synthesiser, sequence player, a DMA buffer list, sound player), SN GCC 2.7.2
build 0006 with the flags above. The saved best (4825) had been tuned under KMC GCC 2.7.2. A plain rewrite from the
target under build 0006, with typed config records and real prototypes, scored 1325 at the first compile.

Two differences were left that no plain spelling gives, and both are `volatile`:

1. `for (i = 0; i < 16; i++) { slots[i].active = 0; }` came out turned round (`li $s5, 15 ... addiu $a0, $a0, -0x18;
   bgez`), where the target counts up (`sw $zero, 0($a0); addiu $s5, $s5, 1; slti; bnez`). `loop.c` reverses an
   innermost loop that has one varying store, no call and **no volatile access** (`!loop_has_volatile`).
2. `R.a = 0; R.b = 0; R.c = 0x100; R.d = -1; R.e = 5;` on one global record: the target keeps the second zero store
   above the store of 0x100, ours let it sink below the constants. `sched.c` (`output_dependence`) keeps two stores to
   different addresses in order only when **both** are volatile.

The source change, and the measured result before and after (scores, the judge used), with the app's exact judge:

- `volatile` on the slot's cleared field: 1050 -> 0 with everything else right.
- `extern volatile` on the record: 60 -> 0. A volatile lvalue on just the pair `R.b`, `R.c` is enough.
- Both missing: 1110.
- Two calls that take the config record they follow (`f(X, &R)`; the target still has `&R` in `$a1` from the stores),
  which m2c dropped: 1440 -> 0 for both, 500 -> 0 for one.
- The first counted loop's `i = 0` belongs to its `for`. The target shows it hundreds of instructions earlier
  (`addu $s5, $a0, $zero` among the first allocation call's arguments) because the scheduler moves it up past the
  calls; written up there it costs 215 (decomp-repair `loop_counter_init_sink` takes it back to 0).

Failed experiments that would otherwise be repeated: 60 orders of the record's stores (60 at best); `volatile` on the
first two members only, or on the zero store with a later one that is not its neighbour (60); the zero as a float (60);
a chained `R.a = R.b = 0` (300); moving the neighbouring scalar stores (430 to 765); `i != 16` as the loop's test (400).

What is controlled evidence and what is one function: the scores are one function's, each edit removed alone from the
exact source. The two compiler rules are read in the GCC 2.7.2 source. decomp-repair rules: `clear_loop_volatile_store`,
`record_zero_store_volatile_pair`, `filled_record_missing_argument` (#3916).
