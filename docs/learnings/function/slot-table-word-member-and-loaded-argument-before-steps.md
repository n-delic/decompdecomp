---
title: a slot table's first member read with lw is a word, and m2c's loaded call argument goes back into the call before the steps (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function looked like: a 64-instruction N64 table initialiser with two loops. The first resolves 14 names with
a lookup that writes a halfword id into a stack slot, then stores `T[id >> 10].f0 + ((id & 0x3FF) << 5)` (8-byte
records) into a word table; the second calls a resolver once per entry (`*d = f(*p, 0, (s8)(bank - 1), 1)`) over two
cursors and a counter. The m2c draft's record typedef was `typedef struct { u16 f0; u8 pad[6]; } Slot;`, and its second
loop read `t = *p; p += 1; i += 1; *d = f(t, 0, ...); d += 2;`.

The source change, and the measured result (fast_judge, then the app's compile_and_diff: matched):
1. The record's first member as a word, `typedef struct { s32 f0; u8 pad[4]; } Slot;`. The target reads it with
   `lw $v0, %lo(T)($at)`, ours with `lhu`; every other instruction was already the target's. 330 -> 130.
2. The second loop as the matched neighbour that fills the same tables writes it: the call reads through the cursor
   and the steps follow it, `*d = f(*p, 0, ...); d += 2; p += 1; i += 1;` (the steps' order after the call does not
   matter: `p; i; d` is also 0). In m2c's order the cursor's and counter's `addiu` are scheduled before the argument
   setup (`move $a1, $zero; li $a3, 1`), in the target after the `lbu` of the bank. 130 -> 0; alone on the saved best
   330 -> 200.
The saved best's `do { i = 0x2A; } while (0);` fence is not needed (0 without it). The first loop's `i < 14U`
(`sltiu`) and the call's fifth argument (`sw $s3, 0x10($sp)`, with `$s3 = 1` hoisted) are the target's: keep both,
although signatures.py suggests dropping the fifth argument.

Failed experiments that would otherwise be repeated: none needed; the pinned library (v0.6.716) offered no child that
improved either state (`prove_chain --families all`, 364 children each), and the current binary's `propose` had no
child retyping the member or inlining the argument.

What is controlled evidence and what is one function: one function. Both steps are now decomp-repair rules
(`slot_record_word_member`, `loaded_argument_call_before_steps`, RetroReversing/decomp-repair#4136), each checked to
reproduce its step's score from the state before it and to make no child on the matched C.
