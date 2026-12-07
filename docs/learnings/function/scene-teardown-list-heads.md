---
title: scene teardown list heads
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g -fno-strength-reduce
evidence: verified
date: 2026-12-07
---

What the function (or case) looked like and the exact compiler and flags:

A 296-instruction N64 scene teardown (KMC GCC 2.7.2, matched neighbours `-G0 -mips3 -mgp32 -mfp32 -O2 -g`): a dozen
`free*()` calls, a two-pass loop releasing handles from three record tables (strides 0x18, 0x34, 0x28) and one word
table, eight list walks of the shape `while (head) release(&list, head->data)` where the list record holds its head at
+4, a texture-buffer free and two zero-fill loops. The machine draft (m2c with autopilot fences, a `goto` outer loop)
was saved at 8109. Matched at 0 in the app with the per-function profile above (applied through a
`compiler_experiments` trial and `suggest`).

The source change, and the measured result before and after (scores, the judge used):

All scores are the app's judge-worker (`fast_judge.py`), with `--flags=-fno-strength-reduce` unless said.

1. Plain rewrite of the draft (real `for` loop, `while` loops, typed records): 17108 under the function's own flags.
2. `-fno-strength-reduce`: the target reads the record tables as `lui at; addu at, at, $off; lw %lo(T)(at)` with
   separate stepped offset registers (s1 += 0x18, s4 += 0x34, s5 += 0x28) and the word table as `sll i, 2` from the
   counter: no giv was reduced. Written as byte-offset counters (`*(s32 *)((u8 *)T + o18)`): 13652 (19443 without the
   flag).
3. Inner handle loops as `h = T[o]; if (h) { k = o; do { release(base + k, h); h = T[k]; } while (h); }` (the target
   copies the offset into s0 before each loop): 13402 -> 5881 with the list walks below written the same way.
4. **List walks: the head read through a pointer local, the record taken from it once per list.** The draft's
   `release((u8 *)&gList - 4, ...)` folds to the constant `gList - 4` (another symbol, `D_..F0`, built apart from the
   head read); the target builds `&gList` once, loads the head through it and keeps `&gList - 4` in a saved register:
   `head = &gList; node = *head; if (node) { base = (u8 *)head - 4; do { ...; release(base, node->data); node = gList; }
   while (node); }`. One base local per list (one shared local is one register for all eight; the target's lists use
   s1, s1, s4, s4, s1, s1, s1, s1). 5881 -> 2455 with the zero-fill loops as pointer walks, -> 1460 with the per-list
   bases. Undoing only this step in the final source scores 10315; decomp-repair `global_head_base_local` writes it
   back (10315 -> 0).
5. Separate pointer locals per loop for the two `PtrList` walks and the two zero-fill loops (a local shared by two
   loops is one global pseudo with the summed refs): 1213 -> 1083.
6. Frame 0x40 with 0x10 bytes nobody uses: an unused `s32 pad[4]` (scaffolding, it only sizes the frame): -12.
7. The word table's base must not be hoisted: loop.c moves `la gSlotEventHandles` out of the outer loop when
   `threshold * savings * lifetime >= insn_count` (insn_count doubled once because the debris base was already
   moved out of the inner loops). `&gSlotEventHandles[i]` emits the shift first (lifetime 1, "not desirable", but the
   wrong register order); the target's base-then-shift order (lifetime 2) is hoisted unless its pseudo is also used
   outside the loop. A local reused later (`m`, the zero-fill counter, as `m = (u32)gSlotEventHandles; slot = (s32 *)m
   + i;`) keeps it in the loop: 1083 -> 450 (scaffolding: a u32 holding an address).
8. The prologue order (which init fills which `jal` delay slot) is sched1's: with `-1` and the debris base as
   ordinary locals (`neg = -1; dbr = (u8 *)gDebrisOwner;`, the debris address added as `(void *)(k + (s32)dbr)` so the
   `addu` keeps the offset first) the init statements' positions decide it; a random search over their positions
   between the calls found the exact order (`i = 0` before freeSpriteList, `neg`/`dbr` before the flag update, `o28`,
   `o34` after stopAllSfx, `o18` after resetSceneState): 180 -> 0. Hoisted by loop.c instead, the debris base always
   takes the load-delay slot after the flag `lhu` (it has the highest luid in the block), floor 180.

Failed experiments that would otherwise be repeated:

- Array-indexed tables (`D_800BCC74[i * 6]`) under the function's flags: strength reduction hoists every base (frame
  0x48, s7/fp used): 17108. Offset counters without `-fno-strength-reduce`: 19443.
- `while ((h = T[o]) != 0)` inner loops: `j` loops (no exit-test duplication): 1283-2278.
- `for` loop with the offset steps in its third clause: 1553.
- Reordering only the init statements while `-1` and the debris base stay loop.c movables: floor 180 over 7,776 and
  720-placement brute forces.
- An explicit debris pointer added as `dbr + k` or `&dbr[k]`: `addu a0, s6, s0` (operands swapped), 540-550.

What is controlled evidence and what is one function:

Step 4 is controlled (undo it in the exact source: 10315; the decomp-repair family restores it). Steps 6-8 rely on
scaffolding (an unused frame array, a counter reused as an address, `-1` and the debris base held in locals) that a
cleaner source might replace; the hoisting thresholds in step 7 are read from loop.c and the `.loop` dumps of this
function (`Insn 213 ... savings 1 not desirable` against `... moved to`).
