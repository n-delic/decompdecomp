---
title: Image-table loader: case labels from the tables, bit-fields, element reads, a multi-set counter
kind: function
compiler: sn-n64-281 -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64
evidence: verified
date: 2026-12-09
---

What the function (or case) looked like and the exact compiler and flags:
An 821-instruction N64 overlay function (linked without its KSEG0 bit) that reads a table of 16-byte image records
from a stream: a first loop switches on a type byte (31-entry jump table) and fills each record, a second loop switches
on the stored type (25 entries, two inner tables and one compare tree) and loads the linked images, a third loop reads
palettes. Flags as above, the function's own; no profile change.

The source change, and the measured result before and after (scores, the judge used):
App judge (`setup.py try`), local `fast_judge` for the steps. Saved best 3486 -> 0:
1. **Case labels read from the ROM's tables.** The saved best's arms were right but under the wrong case values (the
   app's "your data for D_00201E70 differs" line). Read each table from the ROM (the table sits at vram | 0x80000000
   through the code's ROM delta, entries stored without the KSEG0 bit) and relabel; arms the table sends to one
   address are one arm (`case 0: case 2:`). Score went up (3486 -> 3636): the old labels had been tuned for.
2. A parameter reused for a call's result (`bank = alloc(...)`) given a local of its own: the prologue's `addiu $s0,
   $s0, 1` came back (3906 locally). A product shared by two updates computed before a store through another pointer
   (`size = (w >> 1) * h;`), the loads then schedule above it (2876).
3. **`entries[i].field` in every arm, not `entry = &entries[i]; entry->field`** (2876 -> 1690): one `entry` set in
   every arm is a global pseudo; the element read makes cse build the address per block, tied to the shift
   (`sll $s0, $s5, 4; addu $s0, $s0, $s7`). decomp-repair `element_pointer_web_index`.
4. `paletteIndex * 32 + paletteBase` operand order, a plain indexed `for` for the palette loop (1690 -> 1250).
5. **Bit-fields for the mask updates** (1250 -> 580): `size.word = (size.word & 0xFFFF7FFF) | ((t << 8) & 0x8000)` is
   `u32 wflag : 1` after two `u8`s (`e->wflag = t >> 7;`), likewise a 7-bit `hlog`, `wlog` and a header field cleared
   with `& 0xFF80FFFF`. Same instructions after combine, but each bit-field store expands to several RTL insns first,
   and the first loop then had more insns at loop.c time than `threshold * savings * lifetime` (6 * 61..62 here), so
   loop.c stopped hoisting the switch's jump-table address: the target computes it in place (`lui $v0; addiu $v0;
   sll $v1, $v1, 2; addu $v1, $v1, $v0`) where ours had it hoisted and rematerialised in `$t1`.
6. The second loop's `entry` pointer as `entries[i]` too (580 -> 70): the same jump-table hoist, through the per-block
   address sums before strength reduction made them one induction pointer.
7. `i = i - 1 + repeat` as `i += repeat - 1` (70 -> 60, decomp-repair `literal_term_regroup`), and `repeat` (a call
   result narrowed to `u8`, set once) written into the finished loop counter `col` (60 -> 0 in the app; 1 locally, the
   tables the local judge cannot read). sched1 boosts a single-set pseudo's set (`7f000001` in `-dS`'s ready lists)
   and put the `andi` after the next call's argument set-up. decomp-repair `set_once_local_reuse`.

Failed experiments that would otherwise be repeated:
- Duplicating a switch arm (so cross-jumping merges it after loop.c) also stops the hoist, but swaps two saved
  registers (more references to the counter) and, in the second loop, the scheduler moves the type store after the
  arm's loads so cross-jumping starts later: 1005 and 1460, not the target.
- A `do { } while (0)` around the second switch: no change to the hoist (680).
- `u8 func_80104F44(...)` as the matched callee's return type: 6905 (the callers' code depends on `s32`).
- Spelling the narrowing (`& 0xFF`, a temporary, `<< 4`, `sizeof`): identical code; only the multi-set local moved it.

What is controlled evidence and what is one function:
One function. The loop.c threshold (6 * T with T = 61 or 62, from 364 insns hoisted and 373 not) was measured on this
function's loop dumps (`passes.py --save`, `.loop`'s "moved to" / "not desirable" lines). Library families:
`element_pointer_web_index`, `set_once_local_reuse`, `literal_term_regroup` (decomp-repair #2826). No family yet turns
mask-word updates of a union member into bit-fields with the struct's typedef (step 5). `linked_switch_labels` relabels
cases from the linked table bytes, but the local judge (`fast_judge`) said "the ROM has no bytes at D_00201E70" for
this overlay's tables, so a local chain never sees the table rows; the app's judge read them.
