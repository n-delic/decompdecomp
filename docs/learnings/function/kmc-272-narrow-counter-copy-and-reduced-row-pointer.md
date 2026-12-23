---
title: An outer counter's narrow copy before the inner loop, and a table row read through a base pointer the loop pass reduces (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags:

A 312-instruction N64 path-timing pass (KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2`, the function's own profile,
unchanged): four paths, two passes each, and a segment loop (`for (;;)` with `break`) that sums `sqrtf(dx*dx + dy*dy +
dz*dz) / (speed * 1.4666667f)` over a path's points and keeps the smallest total per segment in a 0x50-byte slot record.
Each segment's first point comes from a start table, `slot[seg].start[path]`, and the segment loop calls
`s16 next(s16 point, s16 path)` three times. The target:
- builds the start table's base as `lui/addiu (record + 6); addiu 0x2A`, stores it to `0x3C($sp)`, copies it to
  `0x2C($sp)` at the top of each path and steps it by 2 at the bottom (a reduced pointer), and reads a start as
  `lw $a2, 0x2C($sp); addu $v0, $a2, $v0; lh 0($v0)` with `$v0 = seg * 80`;
- sign-extends the path (`sll 16; sra 16; sw 0x34($sp)`) inside the pass loop, after the select of the first segment,
  and reloads it into `$a1` before each call.
The saved best was 14880.

The source change, and the measured result before and after (scores, the judge used):

Scores from the app's judge-worker (`fast_judge.py`); the last confirmed with `compile_and_diff` (byte-identical).

| step | score |
| :-- | --: |
| saved best | 14880 |
| typed rewrite from the target: records for the path table (`{ u16 count; s16 pad; Point *points; }`), the points (`{ s16 x, y, z; u8 speed; u8 pad; }`) and the slot table, `f32 v[3]` for the vector, `for` loops | 2192 |
| the start read through a view based at the record's slot index member, as the matched callee that reads the same table writes it: `ts = (TS *) &G.slotIndex; startRow = ts->start[0];` before the loops, `*(s16 *) ((u8 *) (startRow + path) + seg * 80)` (alone: worse) | 2573 |
| an `s16` copy of the path, `p16 = path;` right after the segment select (or right before `for (;;)`), passed to the calls (alone, from 2192: 2694) | 10 |
| the row offset in a local, `rowOffset = seg * 80;`, again as the callee writes it (the library's `address_product_staged_local` then `const_mul_shift_factor` does the same) | 0 |

Why, from the loop pass (`loop.c` of the reconstructed 2.7.2 source, confirmed with the `loop` dump of `passes.py`):
- `startRow + path` is invariant in the segment loops, so it is hoisted with a lifetime that spans them, and the path
  loop's `strength_reduce` then takes it (`giv ... reduced`): the stored pointer and its per-path copy. A per-path
  local `row = &G.slots[0].start[path];` is refused instead: its temporary lives one insn before the copy into `row`,
  and `lifetime * threshold * benefit` falls short of the loop's size ("giv of insn 27 not worth while, 126 vs 227").
  The `ts` register is why the init is `ts + 0x2A` rather than one folded constant.
- The argument's sign extension is a compiler temporary, so the pass loop's `scan_loop` may move it out again (case 2
  of "In order to move a register") even past the select's conditional jump; a user variable set after that jump fails
  cases 1 and 3 and stays where the target has it.

Failed experiments that would otherwise be repeated:
- `-fno-strength-reduce` (the target's `lui; addu $s4; lw %lo` table reads look like it): 3981 from the typed rewrite.
- A stepped pointer written out (`starts = &...start[0]; .. row = starts; .. starts++`): 1219, 821-824 with the `ts`
  base; the slots come out in the other order (the reduced pointer is the last pseudo made).
- `ts->start[seg][path]` (2706), `startRow[seg * 40 + path]` (3511), `(startRow + path)[seg * 40]` (2573).
- Every operand order of the final read without the `rowOffset` local stayed at 10.

What is controlled evidence and what is one function:

One function. The library takes the 10 to 0 by itself; from the typed rewrite `prove_chain --families all` stops at 2065
and from the 2573 step at 210, so the two loop-pass steps are on the repair list (1797994972-d082, the narrow copy;
1797995168-8450, the row pointer; together they are one child). The loop-pass reasons were read in the dumps of this
function only.
