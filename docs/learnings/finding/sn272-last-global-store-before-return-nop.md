---
title: a last global store left before jr $ra with an empty delay slot is a volatile global
kind: finding
compiler: SN GCC 2.7.2 (sn-n64-272-0004, sn-n64-272-0006) -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: verified
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:

A 5-instruction N64 flag setter: `lui $v1, %hi(D); addiu $v0, $zero, 1; sw $v0, %lo(D)($v1); jr $ra; nop`. It looked
too short to be whole, but it is: the word before it is the previous function's delay slot, the next word starts
another function. Its profile was KMC GCC 2.7.2, left from an earlier guess; the project's own was `sn-n64-272-0004`.

The source change, and the measured result before and after (scores, the judge used):

`fast_judge.py`, the 0 under 0004 recorded by the app's judge:

| source | KMC 2.7.2 -O2 -g | sn-n64-272-0004 | sn-n64-272-0006 |
|---|---|---|---|
| `extern s32 D; D = 1;` | 70 | 160 | 160 |
| `extern volatile s32 D; D = 1;` | 70 | 0 | 0 |
| `extern s32 D; *(volatile s32 *)&D = 1;` | 250 | 0 | 0 |

SN's compiler moves an ordinary last store into the return's delay slot and leaves a volatile one before the `jr`, so
the `nop` is the evidence. That is not true of KMC: there `-g` alone leaves the slot empty, and without it even the
volatile store lands in the slot (230). The address register names the compiler: SN takes a real register (`$v1`) for the high half,
KMC takes `$at`. The plain source scored closer under the wrong compiler (70 against 160), which held five sessions
there; they tried volatile under KMC and SN without volatile, never both together.

decomp-repair's rule `last_global_store_volatile` writes this store from the three instructions.

Failed experiments that would otherwise be repeated: under KMC, a pointer local, a temporary for the constant and a
char-array symbol all stay at 70. IDO 5.3 and 7.1: 370. SN 0004 `-O1` without volatile: 160.

What is controlled evidence and what is one function: one function, two builds; the KMC, IDO and `-O1` rows were
measured by earlier sessions.
