---
title: model loader that sizes, allocates and hands out one block (IDO, separate locals per phase)
kind: function
compiler: ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 693-instruction N64 model loader. It walks nodes, materials, geometry and textures, turning indices into pointers and
adding up a size; allocates that size once; then walks the lists again, giving every part its piece of the block. The
project default for its file was `-O1`; the target's uopt loops (four copies, a `n & 3; negu` remainder loop) say
`-O2 -mips2`, set for this function alone. m2c's draft scored 100459. MATCHED (0, confirmed by the app).

The source change, and the measured result before and after (scores, the judge used):

Judged with the app's standalone judge, each step kept before the next.

| Source | Score |
|---|---|
| typed C, every list a plain loop | 9996 |
| the size total and the write pointer are one integer local | 6648 |
| the vertex count gets its own local, locals reordered by their homes | 6445 |
| pointer steps in the `for` headers; `size += K` right after `node->data = size`, so the field is loaded again | 5900 |
| in the first loop the cursor is set before the size step | 5505 |
| the second walk over a list uses its own local (`mat2`, `geo2`) | 2815 |
| `size = 0` after both loads; the round-up in steps; the vertex count shares the flag's local | 1240 |
| `size += 7; size &= ~7; size += n * 0x10;` and `src++, dst++` | 660 |
| `m->data = f(size); node = m->nodes; size = (s32) m->data;` | 400 |
| the source cursor is set before the destination's | 160 |
| `flag = 0;` after the call, not before it | 0 |

What it says about IDO:

- uopt gives one variable one register and one home in the whole function. A list cursor that is `$v1` with a home in the
  first walk and another register in the second is two locals; a counter that keeps its register and home through nine
  loops is one, whatever m2c splits it into.
- The homes of locals saved around calls follow the declaration order, first declared highest.
- A flag whose home is zeroed before a `jal`, with `move $a1, $zero` in the delay slot and a reload after the call
  (`sw $zero, 0x48($sp); jal; move $a1, $zero; ..; lw $a1, 0x48($sp)`), is assigned *after* the call in the source.
  Assigned before it, the `move` is missing (160).
- A word at an address that isn't a multiple of four, tested with a mask, is `*(__unaligned s32 *) &p->flags & 3`
  (`lwl`/`lwr`, `andi`).

- Two fields set to -1 with one `addiu $tN, $zero, -1` for each store are pointer fields, `(void *) -1`: uopt hoists one
  integer -1 out of the loop, and loads a pointer constant again at each store (3462 -> 2447 in the draft).

From m2c's draft, JSON rules of decomp-repair now go 100459 -> 2785 (its #4624): unrolled loops back to `for` (77597,
21495), byte steps (16950), the unaligned read (10118), the counter's type (9543), the scaled base (8498), the rounded
cursor (5443), the element read in place (5183), the webs named by their home (3506) and the pointer -1 (2785). What is
still by hand is the block-clearing loop: as1 moves the record cursor's step up between the stores, and every later
access has to move back by it (2397 -> 1472). With that, the loop forms and the declarations written by hand (725), the
library finds the rest: 725 -> 45 -> 20 -> 5 -> 0 (`commuted_factor_sites`, `single_use_inline`,
`void_callee_nonvoid_return`, `product_inline`).

Failed experiments that would otherwise be repeated:

- `#pragma pack` for the misaligned word: the app refuses `#pragma`.
- The flag passed as a second argument, to explain its register: 4115 to 4235 (from 2815).
- `flag = 0;` in the other blocks before the call: 2780 to 3075.
- Storing the block pointer through an `s32 *`: 10230 (from 9996).
- Naming a register's webs by one home when the register is reloaded from two slots merges two variables: 35790 from
  22560.

What is controlled evidence and what is one function:

Every score is one function's. The one-register and home-order rules agree with earlier entries on uopt; the delay-slot
form of the flag was only seen here. Scaffolding in the match: `flag` reused as the vertex count, `size` as the write
pointer, and casts of indices held in pointer fields. No fences, dead code or phantom stores.
