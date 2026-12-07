---
title: A 479-instruction camera framing loop 1536 -> 0: goto back-edge to do/while, hoisted symbol base, hazard-free assembler
kind: function
compiler: SN64 GCC 2.7.2 (0001 cc1, 0004 assembler) -G0 -mips3 -mgp32 -mfp32 -O1 -g
evidence: verified
date: 2026-12-07
---

What the function (or case) looked like and the exact compiler and flags:

A 479-instruction N64 racing-game camera routine: build three rotation matrices, then retry up to 8 times
projecting every active racer to the screen, taking min/max of their screen boxes and nearest/farthest depth, and
nudging an offset vector until the racers' centre is within 3 pixels; then a screen-centre reset, a
leave-the-screen check that calls two race-mode handlers, and a clamped step of a global camera angle pair.
The function's range profile was KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O1 -g`; it matched under
`sn-n64-272-0001-as0004` with the same flags (applied per function through a `compiler_experiments` trial and
`suggest`).

The source change, and the measured result before and after (scores, the judge used):

Saved best 1536 (KMC, app judge). Edits, scored with `fast_judge.py --toolchain sn-n64-272-0001-as0004`:
- The same saved source under the 0004 assembler: 1536 -> 936. KMC's gas pads `mflo` with two nops before a
  `.set noreorder` branch or a line label; the 0004 assembler (VR4300 hi/lo interlocks) never does, and neither does
  the target (`mflo $s2; addu ...`, `mflo $v1; bgez $v1`). Joining the statements onto one line did not remove them.
- The outer retry loop was an m2c `loop_16: ... else { goto loop_16; }` back-edge. loop.c only sees loops the
  parser marks, so nothing was hoisted. Written as `do { ... } while ((abs(dx) >= 3 || abs(dy) >= 3) && iter < 8);`
  with the early `return` when no racer counted, loop.c hoists `&raceObjects`, `&sp40` and the matrix symbol out of
  the outer loop; global.c has no saved register left for them, so `&sp40` spills to 0xB4 and the address constants
  are rematerialised by reload into spill registers at each use (`lui $t0, %hi(raceObjects)` inside the inner loop,
  `lui $a3 ...`). This replaced the volatile pointer scaffolding of the saved best and the frame/spill offsets
  followed (0x9C counter first: declare it before the other spilled locals).
- `loadTransformMatrix(&D_800B2814 - 0x14)` inline in the loop: 615. Through `u8 *pivot` set just before the
  `do`: 0 (with everything else). The family `loop_symbol_offset_base` (decomp-repair) emits this child.
- `s16 count` (the target's `sll/sra 16` before the divide), an 8-byte unused stack array after the `center[2]`
  pair (frame 0xF0, 0x9C counter slot), the struct copy `*(Vec4 *)acc = *(Vec4 *)tmp` (four loads then four stores).
- The first racer scan is `for (i = 0; (i < racerSlotCount) & (found == 0); i++)`; the target keeps a dead
  `move $v1, $zero` (the flag) and hoists the folded `1`. With `found` set only once loop.c moves `found = 0` out
  of the outer loop and local-alloc's REG_EQUIV deletes it (105). A `u8 found` that loop 2 sets to 1 for each
  counted racer keeps it in place: 105 -> 0. `s32 found` instead lets cse share the zero with `i`/`sum` (200-380).

Failed experiments that would otherwise be repeated:

- Lifting the m2c back-edge alone as `for (;;) { ... continue; ... break; }` on the saved best: 2676 (a label inside
  the region is entered from before it, so loop.c rejects the loop).
- Growing any local array to fix the frame moves the counter's spill slot; the missing 8 bytes are a fifth spill
  slot that appears once the outer loop is a real loop.
- `-mcpu=4300`/`-Wa,-m4300` on KMC: does not compile; `-Wa,-mcpu=4300`: no change.

What is controlled evidence and what is one function:

The as0004 nop difference and loop.c's movable rules (a set executed every iteration and set once in the loop is
moved; `loop.c` scan_loop) are compiler facts; the rest is this one function, verified by the app's exact match.
