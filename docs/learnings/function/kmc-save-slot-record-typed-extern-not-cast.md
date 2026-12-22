---
title: a per-slot save record indexed by a parameter is a typed extern array, not a cast of char[] (KMC GCC 2.7.2)
kind: function
compiler: KMC GCC 2.7.2 (gcc-2.7.2-kmc), -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function looked like: a 258-instruction N64 save writer (KMC GCC 2.7.2, `-G0 -mips3 -mgp32 -mfp32 -O2`, the
project's own profile) that stores 22 option bytes with a byte setter, syncs two bytes of the slot at 0x580/0x581 from
two halfword globals (compare, store, mark dirty), then, behind two flags, copies a 16x5 table of 16-byte records
(`char name[12]; s32 value;`) and a 5-record table into the slot at 0x30 and 0x530. The slot is `arg0 * 0x2300` bytes
into one buffer. The target computes `arg0 * 0x2300` once into `$s0`, copies it with `move $fp, $s0` in the outer loop's
preheader, keeps three inner givs (destination pointer, a row-plus-column byte offset shared by the `.value` load and
store, a source pointer added to a copy of the outer row offset), and folds `sym + 0x3C` into the `%lo` of the `.value`
store. After each loop it recomputes `arg0 * 0x2300` for the dirty range.

The source change, and the measured result (the app's judge; `fast_judge.py` gave the same scores): the saved best was m2c's
nested goto loop with the cursors written out (`var_s0 += 0x10`, `var_s4 += 0x50`, `D_8014B1AC + var_s1`) over
`extern char` globals, 395 after 55 attempts. Declaring the globals as what they are and writing plain loops was exact at
once (395 -> 0):

```c
typedef struct { char name[12]; s32 value; } Rec;
extern Rec Table[16][5];
extern Rec Extra[5];
typedef struct { char pad[0x30]; Rec recs[16][5]; Rec extra[5]; s8 b580; s8 b581; char rest[0x2300 - 0x582]; } Slot;
extern Slot saveSlotBuffers[];

if (saveSlotBuffers[arg0].b580 != G1) { saveSlotBuffers[arg0].b580 = G1; markSaveRange(&saveSlotBuffers[arg0].b580, 1); }
/* ... b581 the same ... */
for (i = 0; i < 16; i++)
    for (j = 0; j < 5; j++) {
        copyString(saveSlotBuffers[arg0].recs[i][j].name, Table[i][j].name);
        saveSlotBuffers[arg0].recs[i][j].value = Table[i][j].value;
    }
markSaveRange(saveSlotBuffers[arg0].recs, 0x500);
```

Failed experiments that would otherwise be repeated (each from the exact source by one change):
- The same code with `((Slot *) saveSlotBuffers)[arg0]` over the original `extern char saveSlotBuffers[]`: 4317. The cast
  is pointer arithmetic, not an array reference, so loop.c reduces the whole slot address into a giv (`addiu $v0, $v1,
  -0x30; addu $s6, $a2, $v0`, `sw $v0, 0x3c($v1)`) instead of keeping `%hi/%lo(saveSlotBuffers + 0x3C)` around the
  shared offset. Redeclare the extern; don't cast it.
- The two byte syncs through a local (`off = arg0 * 0x2300; ((s8 *) saveSlotBuffers)[off + 0x580]`) with the loops as
  above: 120. The target's `move $fp, $s0` is cse finding the loop's own `arg0 * 0x2300` (from the member accesses) in
  the register the byte syncs left (hypothesis from the output: cse follows the jumps of the two `if`s), and a local
  of a different expression does not give it.
- Typed `Rec` tables with the slot still in byte offsets from an `off` local: 2212 to 6252.
- `prove_chain.py --families all` on the saved best: no improving child in 400 judged. On the saved best, its plain form
  and the clean rewrite, decomp-repair (the pinned v0.6.716 and main at 1c52417b) offers no record-array child
  (`cast_offset_records`, `global_offset_records`, `indexed_symbol_records`, `symbol_record_loop`,
  `stepped_induction_index` give nothing; `record_slot_table` 1690). Queued as repair request 1797910220-1831.

What is controlled evidence and what is one function: the four scores above are controlled single-change comparisons on
this one function. That a cast of a `char[]` symbol scores far from a declared record array has siblings on the repair
list (7cd5: the cast form 1427 against 0); the cse explanation of the `move $fp, $s0` is a hypothesis read from the
output, not from cse.c.
