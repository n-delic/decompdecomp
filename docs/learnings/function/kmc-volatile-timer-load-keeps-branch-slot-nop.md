---
title: a volatile global's load at the head of a branch's fall-through keeps the slot a nop (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function looked like: a 33-instruction N64 countdown check. It stores the rounded-up seconds left to a
halfword global, calls a menu-sound helper with `t >= 0`, then `if (G <= 0) { gPlayMode = 9; gTimeMark = gGameTime; }`.
The target's guard is `bgtz $v0, .L; nop` followed by `lui $at, %hi(gGameTime); lwc1 $fv0, ...; addiu $v0, $zero, 9`.
Every other instruction of the saved best was already right; only two rows were reordered: ours moved the
`addiu $v0, $zero, 9` into the branch's delay slot.

The source change, and the measured result before and after (app judge, `fast_judge` and `compile_and_diff`): declare
the timer global volatile, `extern f32 gGameTime;` becoming `extern volatile f32 gGameTime;`. 160 -> 0 with no other
edit (the saved best's m2c scaffolding left as it was), and 0 with a plain rewrite too (`s16 t`, no stray call argument).
reorg.c's `fill_slots_from_thread` takes an insn from the fall-through thread even past one it can't move (the two-word
`lui; lwc1` macro), but not past a volatile memory reference: the slot stays a `nop`. The scheduler had already put the
load first (its latency), so the volatile load is what the thread scan meets first. decomp-repair rule
`branch_slot_load_extern_volatile` (#4087) declares an extern volatile where the target's conditional branch has a `nop`
slot and its fall-through opens with a load of that extern.

Failed experiments that would otherwise be repeated: the read held in a local before the store
(`g = gGameTime; gPlayMode = 9; gTimeMark = g;`) scored the same as without it (530 in a rewrite whose `~t >> 31`
argument was wrong on its own): the scheduler orders the two the same way, and the `li` still goes into the slot. A volatile cast at the read (`*(volatile f32 *)&gGameTime`): the slot becomes a `nop` but
gcc builds the address in a register (`lui $v0; addiu $v0; lwc1 ($v0)`), 255.

What is controlled evidence and what is one function: one function; the reorg rule is from the compiler's behaviour
(the same mechanism as `last_global_store_volatile` for stores before `jr $ra`).
