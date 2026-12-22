---
title: IDO -g3 -O1 shapes from seven hand matches (record globals, by-value pairs, jump tables, frame gaps)
kind: finding
compiler: IDO 5.3 -g3 -O1 -mips1
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

Seven N64 functions of one game (79 to 750 instructions: an input-repeat reader, HUD and camera initialisers, a
pause-menu switch, a save-block packer, a racer-to-sound-slot copy), profile `-g3 -O1 -mips1 -G 0 -non_shared
-Xcpluscomm -Wab,-r4300_mul`. Every one matched under `ido-5.3` (and most under `ido-7.1` too); the same C without
`-g3` scores 400 to 1900 higher, so a function that has `nop` after loads and reloads every local from the stack
wants `-g3` before any source change.

The source change, and the measured result before and after (scores, the judge used):

- A global record read by member, `D.x`, compiles to `lui $at; lwc1 %lo(D + 0x10)($at)` per read. Where the target
  builds the record's address first (`lui $r, %hi(D); addiu $r, $r, %lo(D)`, then `lwc1 $f, 0x10($r)`), write
  `(&D)[0].x` (or declare `extern T D[]` and read `D[0].x`): 6250 -> 0 on a 463-instruction function together with
  the next item. Rule `ido_record_global_zero_element` (decomp-repair #4418), the record twin of
  `ido_pointer_global_zero_element`.
- A void function whose body is one `if (c) { ... }` matched only as `if (!c) return;` followed by the body
  (1985 -> 0); `ido_void_tail_guard_return` makes that child.
- `if (G-- < 1)` on a global: one `lw`, `slti` on the old value, `addiu -1`, the store in the delay slot. m2c writes
  it as `G -= 1; if (G < 0)` (1200); rule `global_postdec_old_value_test` (decomp-repair #4404).
- Two 4-byte records passed by value are each copied to the outgoing argument slots through `$at` (`lwl/lwr/swl/swr`);
  one 8-byte record copies its second word through a `$t` register instead. When the target uses `$at` for both
  words, the callee took two `{ s16 x, y; }` arguments (895 -> 0 with the frame item below).
- A `switch` on an `s16` whose table (`lhu`... `jr`) has an entry for 0 that jumps to the break: the source had
  `case 0: break;`. Without it IDO compiled cases 1..4 as compares (no table); with `(u16)` on the operand it adds an
  `andi`.
- Frame slots nobody reads (a byte at `0x27`, a halfword at `0x1C`): IDO -O1 gives every declared local a home in
  declaration order, first declared highest, so an unused local declared in the gap is what reproduces the target's
  offsets. Locals that the target stores in the opposite order (`dist` at 0x1C, `dx` at 0x24) are declared in the
  opposite order (4 -> 0).
- `a.r = a.g = a.b = v;` chains keep `v` in an `$s` register across the stores, which is how a store run with an
  `$s0` source and no call reads.

Failed experiments that would otherwise be repeated:

A 79-instruction distance check (`dx*dx + dz*dz`) stays at 235: ugen keeps `dx` in a register where the target
reloads it. Tried: `dz` computed inside the argument, `dx` as a union, struct or array member, `*&dx`, casts, `&dx`
taken, extra blocks, both statements on one line, `-g1`/`-g2`, `-O0`; a label between the two statements gives the
target's `dx` code but also reloads the earlier values (350), and `volatile` loads twice (170, diagnostic only).

What is controlled evidence and what is one function:

The record-global and post-decrement rules are controlled: on functions whose source differed only there, each
rule's child is byte-identical to the source the judge scored 0. The frame-gap, by-value pair and `case 0` items are
one function each, judged 0 by the app's judge.
