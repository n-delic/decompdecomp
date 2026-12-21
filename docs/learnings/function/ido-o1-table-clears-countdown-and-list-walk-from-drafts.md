---
title: IDO -O1 -g3: four small loops from m2c drafts (table clear, countdown, list walk, byte compare)
kind: function
compiler: ido-7.1 -g3 -O1 -mips1 -G 0 -non_shared (the countdown: ido-5.3, same flags)
evidence: verified
date: 2026-12-21
---

Six N64 leaves of 26 to 37 instructions, saved at 405 to 895 under a wrong profile. Under `-g3 -O1 -mips1` the plain
C matched; what the drafts lacked is below, each as a decomp-repair rule (#3895).

| Shape in the draft | Written as | Score | Rule |
| --- | --- | ---: | --- |
| `p += 4; v = FIELD(p, T *, 4);` where the target loads at 0 through the stepped register | offset 0 (m2c counts the step twice: a wrong program) | 1161 -> 1011, then 0 with existing families; 150 without | `stepped_pointer_double_offset` |
| `t = i + 1; T[i].b = 0; i = t;` in `do { } while (t < N)` | `for (i = 0; i < N; i++)` with the stores in the body | 1360 -> 0 | `stepped_copy_do_while_for` |
| `*(&X + (i * 4)) = 0` with X of unknown type | `*(s16 *) ((u8 *) &X + (i * 4))`, the width read from the target's `sh`/`sb` | 1105 -> 0 (400 without) | `unknown_symbol_indexed_width` |
| `t = n - 1; n = t; n = t - 1; if (t != 0) { do { f = n != 0; ..; n -= 1; } while (f != 0); }` | `n--; while (n-- != 0) { .. }` | 1302 -> 560, then 0 with existing families; 115 without | `countdown_flag_do_while` |
| `i = 0; if (n != 0) { loop: ..; if (t >= n) goto end; goto loop; } end:` | `for (i = 0; i < n; i++)` | 797 -> 260 -> 7 | `guarded_goto_count_for` |
| `if (*q != *p)` | `if (*p != *q)`: the right operand's pointer is loaded first | 7 -> 0 | `memory_equality_operand_swap` |

## Notes

- The two clears need one statement per line in the `for` body: on one line they stay at 280, because the assembler
  orders by line.
- The table clears without `-g3` stop at 60, with `-mips2` at 180.
- A base address kept in a register over two reads (`lui $t6; addiu $t6; lwc1 0x28($t6)`) comes from `D[0].x`, `D->x` or
  a cast of `&D`. `D.x` of a plain extern struct folds the address into each load (825).
