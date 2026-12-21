---
title: IDO -g3 -O1 forms that closed ten far-off functions (LZSS ring store on one line, record element 0, compare mirrors)
kind: function
compiler: ido-5.3 -g3 -O1 -mips1
evidence: verified
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:

Ten functions of an N64 racing game that the O1 lift sweep had left at 2,900-4,300 (94-146 instructions), all
`ido-5.3 -g3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712` (each also exact or close
under ido-7.1). Written fresh from the assembly, not from the sweep's best, every one was within a few rows at the first
compile: an LZSS decoder (Okumura's form), a `sprintf` of a record's fields into a 200-byte line ring, a range-table
lookup with a switch, a lap update over 0x6C-byte player records, a float factor switch, a state dispatcher storing
handler pointers, a node list walk with a `Vec3 stack[16]`, a seven-row column copy.

The source change, and the measured result before and after (scores, the judge used):

- LZSS decoder, 136 insns: with every statement on its own line, 120 (4 reordered rows: the ring store `sb` lands before
  the back branch `b` instead of in its delay slot). `buf[r++] = c; r &= 0xFFF;` on one line (as Okumura's source
  writes it): 0. Under `-g3` the assembler schedules only within a line. decomp-repair rule
  `postinc_store_mask_line_join` (#3976). The `putc` replacement `*out = c; out++;` on one line with
  `if (--size == 0)` on the next, and `c = buf[(i + k) & 0xFFF]; count++;` on one line, are what the hand source had.
- Range lookup, 130 insns: a record global read as `extern Car D[]; D[0].f258` gives the target's
  `lui; addiu; lh 0x258(reg)` (a plain `extern Car D;` folds into `%lo` and is wrong); `case 1:` added before
  `default:` turns the compare chain into the target's jump table (`default_neighbour_case`); `X >= lo && X <= hi`
  instead of `hi >= X` moved a register pair four blocks later, 645 -> 0 (`conjunct_relational_mirror` offers it).
- Lap update, 135 insns: `if (D_lap > D_best[p->id])` instead of `D_best[p->id] < D_lap` made every later register
  agree, 3400 -> 0 (`relational_operand_mirror`'s first child). Pool doubles 0.4/0.2 written as literals.
- Float factor switch, 133 insns: locals declared in the reverse of their frame homes (`result` 0xC, `factor` 8,
  `idx` 6), 605 -> 0 (`local_declaration_order` offers it).
- A `register s32` flag (`s0`) declared after the stack locals: declared first it took the top frame word and shifted
  every home by 4.
- Seven-row copy, 102 insns: the lift's best (4310) was exact once its two `fenceN:;` labels were dropped; the lift took
  them early and never offered them back (a lift needs an `unfence` step that offers each fence gone).
- IDO -O1 kept both functions' `switch` values in `$s0` (a dispatcher and a menu loop): a saved register that only
  feeds the compare chain or the table index is the switch itself, not a `register` local.

Failed experiments that would otherwise be repeated:

- `((Car *)(D_base + 0x88))[0]` and a constant pointer `(*(Car *)0x8019DF68)` for the materialised base: worse (the
  constant folds into each load).
- One `[7][20]` array for seven byte tables 20 apart: IDO CSEs the base and the target reads each by its own `%lo`.

What is controlled evidence and what is one function:

Each change was judged alone against the version without it (fast_judge, the app's judge-worker, on current origin/main);
the line join is controlled (one-per-line 120, joined 0, from both the post-increment form and m2c's
`buf[r] = c; r = (r + 1) & K;`). Three of the ten sit in segments the running app maps at old addresses, so the app's
trial disagreed there (relocation rows only); those wait for the reimport.
