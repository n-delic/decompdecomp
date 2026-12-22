---
title: KMC GCC player-slot setup: ternary loop bound, one call-result local, and do/while(0) fences as scheduler barriers
kind: function
compiler: gcc-2.7.2-kmc
evidence: controlled
date: 2026-12-22
---

A 173-instruction N64 setup function, `gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2`. For each player it reads a start
position, marks a range of 21 slots free (`D[j].free = 1`, the range picked by whether the player is the first),
then makes four calls to a slot-search helper, each storing the found slot's `free`/`pos` pair and a row of a
`[][4][17]` table, and finally sets a per-player flag. The target holds the constant 1 in `$s6` and three
strength-reduced cursors (`$s4` the start-position pointer, `$s5` the flag offset, `$s2` the row offset `+0x110`).

Steps, judged with the app's judge (`fast_judge.py`, confirmed with `compile_and_diff`):

- m2c's draft: 5321. Written by hand with typed tables (a `{ s32 free; s32 pos; }` record over the two neighbouring
  symbols, `s32 T[][4][17]`, the lookup tables as record pointers) and subscripts for every cursor: 1605.
- The fill loop's test as a ternary of two compares, `for (j = i ? 0 : 21; i ? j < 21 : j < 42; j++)`, not
  `j < (i ? 21 : 42)`: 1315. The target enters the loop at its test (`j` to `beqz $s1` with `slti 0x2A` in the slot):
  jump.c does not copy a loop test that contains a jump.
- One result local `cur` for all four calls and `first = cur;` after the first call's stores, the last call reading
  `first`: 960 (alone on the 1605 source: 1270). The target makes the copy late (`jal; move $s3, $a1`).
- decomp-repair `local_weight_ladder`: `do { pos = D[i]; } while (0);` and `do { F[i] = 1; } while (0);`: 0.

Why the fences: in GCC 2.7.2 a `NOTE_INSN_LOOP_BEG`/`END` is a full barrier for the first scheduler (sched.c,
`sched_analyze`: loop notes set `reg_pending_sets_all` and flush the pending lists), and sched1 runs before register
allocation. Without the fence sched1 moves the flag store and the loop's tail (`playerCount` load, counter steps)
above the last `[][4][17]` store: stores to two different symbols never conflict (`memrefs_conflict_p` compares
their symbols), and an in-struct store at a varying address never conflicts with a scalar load at a fixed one.
The moved code lengthens the first result's life (48 live insns instead of 42 after local-alloc), so its priority
(1.83) falls below the last call's own pseudo (2.00) and it loses `$v1`.

Failed experiments (none reached 0 without the fences):

- Store orders of the four groups (every order of `pos++`, `free = 0`, the wrap, `.pos`, the table store): best 50,
  with the last group's table store before `.pos` (the target has `.pos` first).
- `volatile` on the flag table, `playerCount`, the start table or the next word: 960 to 2725.
- `playerCount` as a record member (in-struct at a fixed address, so the stores conflict with its load): 940; it
  keeps the load in place but not the table store.
- Pointer walks for the start table or the flag table, `*(T + i)`, `*T[i][pos]`: 960 to 2869.
- Outer loop as `do`/`while`/`for` with the flag store in the increment: 940 to 978.
- `do { } while (0)` around each group's stores (a macro's shape): 85 at best.
- One fence anywhere: 35 at best (on the flag store; `$s4`/`$s5` then exchanged). prove_chain over every family
  but the weight/fence ones from that 35 and from the 50: nothing.
- Four separate result locals: 3905; the copy before the first group's stores: 3725.

Controlled: the scheduler-barrier mechanism (read in sched.c and seen in the sched1 orders of the fenced and
unfenced sources). One function: the scores and the step list. The match relies on the two fences.
