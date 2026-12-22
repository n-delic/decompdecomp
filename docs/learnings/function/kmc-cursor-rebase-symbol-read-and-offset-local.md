---
title: KMC GCC 2.7.2 a byte cursor stepped beside a do-while counter is BASE + i * K set at the body's top; the table read beside it is at the target's own symbol, and repeated (i << 6) record stores share one offset local
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 245-instruction N64 menu setup (gcc-2.7.2-kmc `-G0 -mips3 -mgp32 -mfp32 -O2`, the function's own profile) whose init
branch fills 16 records of 0x40 bytes in a counted `do { } while (k < 16)`. Each pass passes a 0x14-byte name record to a
call and scales a matrix by a float read from the same record (+0x10). The target keeps `$s6` = name record pointer
(`lui/addiu %lo(D_800B1E80)`, stepped 0x14), `$s5` = the `k * 0x14` offset giv with the symbol in the load
(`lui $a2, %hi(D_800B1E90); addu $a2, $a2, $s5; lw $a2, %lo(D_800B1E90)($a2)`), and `$s1` = the `k * 0x40` offset giv
for five record stores (`lui $at; addu $at, $at, $s1; sw ..., %lo(D_80169B6C)($at)`), `$s2` the matrix pointer.
The saved best stood at 395: a user cursor `p6 = D_800B1E80; ... p6 += 0x14;` and the float read as
`*(f32 *)(((D_800B1E80 + 0x10)-16) + k * 0x14)`, a search artefact that reads the wrong address (+0).

The source change, and the measured result before and after (scores, the judge used):

`fast_judge.py`; the final source also by the app's `compile_and_diff` (matched, 245 instructions):

| Source | Score |
| --- | --- |
| saved best | 395 |
| A: float read `*(f32 *)(D_800B1E90 + k * 0x14)`, alone | 815 |
| B: `p6 = D_800B1E80 + k * 0x14;` at the top of the body, init and step dropped, alone | 938 |
| C: `off = k << 6;` at the top of the body, the five stores `*(T *)(D_80169Bxx + off)`, alone | 395 |
| A + B | 70 |
| A + B + C | 0 |

- **A + B.** With a user cursor (a biv) beside the counter, loop.c reduces the float read's address into a pointer of its own
  (`lw ($s6)` / `lw 0x10($s6)`). With the cursor written as `BASE + k * 0x14` it is a giv, the `k * 0x14` product is a giv
  of its own, and the read is expressed from it with the symbol in the load, as in the target. Only the symbol the target's
  relocation names works: `D_800B1E80 + 0x10 + k * 0x14` (same address) is 1145 with B, `((Ent *) D_800B1E80)[k].scale` 1528.
- **C.** At 70 only `$s1`/`$s2` were exchanged: `explain_regs.py` gave the matrix pointer (13 refs / 48 live, 0.81) priority over
  the `k << 6` offset giv (15 refs / 58 live, 0.78). Staging the product in a local before the stores flips it (0). The current
  decomp-repair `temporary_hoist` reaches the same 0 from the 70 state (its child stages `k << 6` for the first matrix
  argument instead).

decomp-repair: B is `loop_cursor_element_at_head`'s do-while sites (#4153); C is `temporary_hoist` (in 0.6.1127, not found
under the pinned 0.6.716's 400-variant prove_chain cap); A needs symbol arithmetic a rule can't do and is on the repair list.

Failed experiments that would otherwise be repeated:

- Earlier agents: a separate pointer plus index (1441), `u32` bit-cast constants (4461).
- `D_800B1E90 + k * 0x14` with the name inline as `D_800B1E80 + k * 0x14` (920: the reduction goes the other way round), the
  name local set after the read or just before the call (1446, 920), a user byte offset `off += 0x14` beside the cursor (1421).
- Typed 0x40-byte records for the five stores (`((Obj *) D_80169B30)[k].c = 2`): 3040; typed matrix arguments: no change (70).
- A `for` loop, a matrix pointer local, `k = 0` moved: no change (70). `p6 = D_800B1E80; p6 += k * 0x14;` (two statements): 1120.

What is controlled evidence and what is one function:

One function, verified by the app's judge, each edit measured alone and together on the same compiler and flags. The loop.c
reading (a user biv cursor versus a giv) is a hypothesis from the output, not traced in the dumps.
