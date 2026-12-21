---
title: A resource relocator: locals stepped in place, and an append written with the counter (SN GCC 2.7.2, 530 -> 0)
kind: function
compiler: SN GCC 2.7.2 (sn-n64-272-0006) -G0 -mips3 -O2 -mgas
evidence: verified
date: 2026-12-21
---

A 116-instruction N64 function that relocates a file's pointers, then scans its display list and appends
`{address, type}` pairs through a sparse `switch` in a loop. It was saved at 530 under KMC GCC 2.7.2 `-O1
-fschedule-insns`; that source scored 2325 under the right profile, `sn-n64-272-0006 -G0 -mips3 -O2 -mgas`. The matched C
scores 6135 under `sn-n64-272-0004` and 480 under KMC `-O2`.

A plain rewrite under that profile went 1460 -> 375 -> 0 (standalone judge; the app then recorded the match). Each
decisive spelling, put back alone in the matched source:

| m2c's or an ordinary spelling | Score | The source |
|---|---|---|
| `a1 = base; ... a1[4] = ..; a1 += 2; n += 2;` | 1400 | `base[4 + n] = ..; n += 2;` |
| `q = p + 1; ... *q ...; p += 2; q += 2;` | 675 | `p[1]`, `&p[1]` |
| `base[2] = (base[0] - p) >> 4;` | 335 | the counter local holds it |
| `n = (base[0] - p) >> 4;` | 270 | `n = base[0] - p; n >>= 4;` |
| `p = *(u32 **) base[4];` | 215 | `p = (u32 *) base[4]; p = *(u32 **) p;` |
| `p = (u32 *) (base[i] + d); base[i] = (u32) p;` | 105 | `base[i] += d; p = (u32 *) base[i];` |
| the `case` lines in m2c's order | 75 | sorted by the constant each arm stores |

What to read in the target:

- `lw $a2, 0x10($a0); lw $a2, 0($a2)` and `subu $a3, ...; srl $a3, $a3, 4`: one local, stepped one operation a statement.
  The one-expression form gives the half-way value a scratch register.
- `addu $v0, $v0, $a0; addu $a2, $v0, $zero; sw $a2`: the sum was stored first and then read back into the local.
- A run of `addiu $sN, $zero, K` before the loop label: the constants the arms store, in the source order of the arms.
- `addiu $t0, $a2, 4; addu $a1, $a0, $zero` right before the loop label: cursors the compiler made from indexed reads.

Swapping the stores of `base[1]` and `base[2]` changes nothing (0 both ways). A header struct for the first fields, beside
the plain word pointer, scored 592: its second base pointer takes a register of its own.

The decomp-repair rule `local_stepped_in_place` writes the three stepped forms (710 with all three put back -> 0). The arm
order (`switch_case_order`) and the cursor form (`lockstep_cursor_index`) are on the repair list.

This is one function: the scores are the exact judge's, but which compiler pass decides each row was not traced.
