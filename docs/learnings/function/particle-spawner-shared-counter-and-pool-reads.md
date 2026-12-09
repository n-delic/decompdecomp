---
title: A particle spawner's shared arm counter, clamp copy-back and pool reads placed after calls
kind: function
compiler: sn-n64-281 -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64 (+ -mno-check-zero-division per function)
evidence: verified
date: 2026-12-09
---

What the function (or case) looked like and the exact compiler and flags:

A 620-instruction N64 particle spawner in an overlay linked without its KSEG0 bit (pool words at 0x217Dxx, read as
`lui $at, 0x21; lwc1`). An `if`/`else` on an object pointer: one arm loops `for (i = 0; i < count; i++)` with a float
bound (the `cvt.d.w; bgezl; add.d 2^32` unsigned conversion), the other divides a float-derived count by a joint
count, clamps it to 1..2, and runs a joint loop around a spawn loop; each loop body is three random vectors and a spawn
call. The function's own profile, plus `-mno-check-zero-division` (the target's `divu` has no `break 7`).

The source change, and the measured result before and after (scores, the judge used):

`fast_judge.py` with `DD_EXTRA_FLAGS=-mno-check-zero-division` (the app's judge-worker); the saved best was 1325 in the
app, 1035 with the option. Each step is a decomp-repair family now (RetroReversing/decomp-repair#2842):

- A search's `f32 __repair_fzero = 0.0f;` read by three stores, written `v[0] = v[1] = v[2] = 0.0f;`: 1035 -> 790.
  The local was one pseudo live from the entry (`mtc1 $zero, $f23` in the first block); plain `= 0.0f` stores became
  `sw $zero` (1500). `literal_local_store_chain`.
- Raw pool reads held in locals (the stand-ins for float literals the app can't link in this overlay yet) moved to
  where the literal was first used: after the first call (`lui; lwc1 $f22` follows a `jal` in the target), and into a
  spawn call's argument (`f(.., k = *((f32 *) 0x217D80), (f32) (rand() % 50 + 100))`), because GCC 2.8 computes the
  arguments that make calls first: 790 -> 670 -> 550. `pool_read_local_sink`.
- m2c's clamp `lim = 2; if (n < 3U) { lim = n; } n = 0;` (the count's name reused for the outer counter) written as
  the in-place clamp (`n = lim;` after the `if`, the bound read as `n`, the counter a local of its own): 550 -> 480.
  The counter split alone was 600. `clamp_copy_back_split`.
- `r = rand() % 3; i += 1; f = g(K) + C; spawn(0xD, r, .., f, ..)` with both staged results written as the call's
  arguments: 490 -> 230 (inlining only `r` was 1245). The compiler's own argument temporary is tied to the remainder's
  `subu $s0, $s0, $v0`; m2c's `r` was not. `staged_call_args_inline`.
- `p = obj->m20; if (p != NULL) {` as `if (obj->m20 != NULL) { p = obj->m20;`: the target's `lw $v0; beqz $v0; ..;
  move $s7, $v0`, 230 -> 115. `guard_member_reread`.
- `v = ((s32) (f - big)) | 0x80000000;` as `v = (s32) (f - big); v |= 0x80000000;` (the `or` writes over the
  conversion's register): 115 -> 105. `constant_operand_step`.
- The first arm's counter retyped `u32` (its conversion is GCC's own `(double) unsigned`), its goto loop as a loop
  (`goto_backward_loop`), and the two arms' counters as one variable: 105 -> 55 together (each alone 105 or 125).
  global.c ranks one variable by both arms' references, which put the joint counter in `$s1` above the spawn loop's
  counter, as in the target. `unsigned_counter_conversion`, `branch_counter_share`.
- The search's `do { lim = n; } while (0);` fence in the clamp's arm dropped (it weights the count's references by
  one more loop depth and the count outranked the spawn counter, 60 -> 0); `clamp_copy_back_split` writes the arm plainly.
- The spawn loop stays as m2c wrote it (`j = 0; if (lim != 0) do { .. } while (j < lim);`): a `for` gives `j` two more
  weighted references and it outranks the shared counter again (0 -> 55 in the hand chain).

Replayed with the library alone (the new families plus `goto_structure_repairs`, best child each step, fast_judge):
1035 -> 790 -> 670 -> 550 -> 480 -> 350 -> 220 -> 105 -> 105 -> 105 -> 105 -> 0 (literal chain, two pool reads, clamp, two staged calls, guard, or-step, unsigned counter, goto loop, shared counter).

The app's judge: 1325 -> 530 -> 300 (`setup.py try`, without the option), and the trial with
`-mno-check-zero-division` was EXACT; `suggest` with the compiler, flags and source saved it as the function's match.

Failed experiments that would otherwise be repeated:

- `cnt = (cnt < 3) ? cnt : 2;` becomes `if (!(cnt < 3)) cnt = 2;` (a `beql`), 885; a separate `lim` with the ternary,
  990. Only the explicit `lim = 2; if (cnt < 3) lim = cnt; cnt = lim;` gives the target's `move` pair.
- `do { } while (0)` around the joint-counter call (more loop depth for the counter): 1430. A split increment
  (`i += 2; i -= 1;`) lifts the counter above the count and the divisor constant but not above the spawn counter (35).
- `*(const f32 *)ADDR` reads are not hoisted or shared by cse: an unchanging `MEM` only comes from the pool.
- A `for` outer loop needs its pool reads before the guard (330).

What is controlled evidence and what is one function:

One function. The scores are fast_judge's (the app's judge-worker) and the app's own; the register explanations are
read from passes.py's allocation table (refs, live length, priority) before and after each step.
