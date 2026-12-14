---
title: SN 2.8.1 record initialiser: loop bound read back from the stored field, word addend staged
kind: function
compiler: sn-n64-281 -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64
evidence: observation
date: 2026-12-14
---

What the function (or case) looked like and the exact compiler and flags:

A 46-instruction leaf of an N64 bowling game (no frame) that takes ten arguments, stores them into a record
(`sh` x4, `sb` x3, `sw` x2), then walks the record's list (`count` entries of 16 bytes) summing a word field of each
entry into a 16-bit total (+4 for a null entry, -3 for one global object) and stores a centred coordinate. The
address range was set to KMC GCC 2.7.2; its matched caller and the compiler map say SN GCC 2.8.1 `-mfp64`, and
`lui $v0; addiu $t4, $v0, %lo(sym)` (the symbol split into a temporary) is SN's, never KMC's here. KMC kept the
word load but could not reach the allocation; SN reached everything but narrowed the word load to `lhu 0xa`.

Target signs to read: the register arguments are stored before the stack arguments are loaded, and the loads reuse
`$a0..$a3` (they follow the stores); `lw $v0, 0x24($sp); move $t3, $v0` (the bound kept in a copy); counter, total
and the compared address in `$t0, $t1, $t4` before the record pointer `$t2`; a test-at-top loop closed by `j`.

The source change, and the measured result before and after (scores, the judge used):

`fast_judge` under the SN profile; app's judge confirmed the 0 through a `compiler_experiments` trial + `suggest`.
- Saved best (m2c, raw `M2C_FIELD`, an `f32 unused_parameter`): 610 under KMC, 810 under SN.
- Drop the phantom parameter (callers pass ten: `signatures.py` said so) and write the record as struct members
  (`struct_retype_raw_offsets`): still 810.
- Then, needed together (each subset measured on the retyped source):
  1. `loop: if (i < count) { ... goto loop; }` -> `while (1) { if (i >= p->count) break; ... }`, the bound read
     back from the field just stored. A real loop gives loop notes (refs inside count by depth, so the counter, total
     and address outrank the record pointer) and loop.c hoists the field load into a copy (`move $t3, $v0`);
  2. `total = total + o->w;` with a `u16`/`s16` total -> `x = o->w; total = total + x;` with `s32 x`: the narrowing of
     `(u16)(total + o->w)` otherwise narrows the load to `lhu 0xa`;
  3. m2c's `__base_X = &X;` above the zero inits moved after them.
  Loop alone 465, loop + order 200, loop + temporary 265, all three 0. Goto loop with the field bound 1300; `while`
  with the parameter bound 1050; `for`/`while (i < n)` rotate the loop (2650).
- decomp-repair family `stored_bound_while_readback` emits that combination as one child from the saved best.

Failed experiments that would otherwise be repeated:

- KMC 2.7.2 with every shape above: best 450 (allocation: it splits the symbol load late, `lui $t3; addiu $t3, $t3`).
- Stack arguments as a struct passed by value, or `volatile` parameters, to get the loads after the stores: the
  struct got the right order (655 under KMC) but is unnecessary once the loop is real under SN; plain `s32`
  parameters match.
- `volatile s32` on the entry's word field also kept the `lw` (0), but the `s32` temporary is the plain spelling.
- `-mcpu=r4600`, `-fno-schedule-insns`, `-O1`, SN 2.7.2 builds (0001/0004/0006/970404): none closer.

What is controlled evidence and what is one function:

One function; the subset scores are controlled (same source, one edit toggled, same judge). The reasons (loop-depth
weighted refs, loop.c hoisting the invariant field load, tree-level narrowing) are hypotheses from the cc1 dumps
(`passes.py`), not read in SN's source, which is not public.
