---
title: IDO -O2 -mips2 video register writer, from the m2c draft to exact in ten steps
kind: function
compiler: ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-22
---

A 190-instruction N64 SDK routine: it reads the current field, picks one of two register rows of a mode record, scales a
value by a float, writes thirteen memory-mapped registers, then swaps two context pointers and copies a 0x30-byte
record. Its saved profile was `-O1 -mips1` and a score lead pointed at `-O3 -mips2`. The target's `beql` with filled
slots and no `nop` after a load says `-O2 -mips2`.

**Hand match.** C written from the assembly with typed records was exact on its first compile (0; 20456 under the
saved profile, 16161 under `-O1 -mips2`). It was applied with a compiler trial and `suggest`.

**From the m2c draft**, judged standalone under `-O2 -mips2` (each step on top of the ones before):

| Step | Score |
| --- | --- |
| m2c draft | 13211 |
| `(f32) t; if (t < 0) v += 4294967296.0f;` as `f * t` with a `u32 t`, and the or-mask `0x4F000000` as `~0xFFF` | 9336 |
| `M2C_MEMCPY_ALIGNED` after a pointer swap as `B = A; A = s; *B = *A;` | 6406 |
| spill copies (`sp44 = var_a1;`) and the call arguments left in `$a1`..`$a3` dropped | 5087 |
| the flag halfword tested in place instead of through a temporary | 4262 |
| registers as `*(volatile u32 *) 0xA44000NN` instead of plain symbols | 846 |
| `x = x \| (y & M)` as `x \|= y & M` | 26 |
| the row pointer `p = b + i * 0x14` as a subscript at each use | 21 |
| the call written first in `call() + field` | 16 |
| variables named after their spill slots, unread locals dropped | 14 |
| declarations in the order of the homes | 0 |

decomp-repair #4477 has the rules for the steps the library lacked; `allocation_lever` and `ido_sp_declaration_order`
already did the call operand and the declarations.

What to reuse:

- m2c's or-mask can be a wrong constant. After an unsigned float conversion `$at` still holds `lui 0x4F00`, and m2c
  gives that value to a later `and` whose `addiu $at, $zero, -0x1000` it lost track of. Read the mask in the target.
- `lui $t7, %hi(REG)` with the `sw` through `$t7` is a store to a literal address; a store to a plain symbol goes
  through `$at`. At `-O2` the two can be ten instructions apart.
- m2c's `spXX = var_aN;` before a call is the compiler saving a register. The slot is that variable's home: here seven
  locals (some kept only in registers) filled the frame from 0x44 down to 0x2c in declaration order.

Failed or misleading:

- Keep the masked value in its `u32` local. Written inside the product, with every other edit in place, it scored 4425:
  the float is loaded after the conversion and the temporaries after it all move.
- A row pointer kept as a declared local costs 9 at the end: it takes a frame word, so its spill moves from 0x24 to 0x20,
  and its `addu` has the operands the other way round.
- Earlier sessions tuned byte-pointer C under `-O1` and `-O3 -mips2` and stopped at 12497 and 6964.

This is one function. The steps' scores are measured, and the reasons given for them were not tested on others.
