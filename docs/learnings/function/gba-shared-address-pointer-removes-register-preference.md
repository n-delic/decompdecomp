---
title: A shared address pointer removes a register preference, and a zero XOR argument leaves a dead movs
kind: function
compiler: old_agbcc -mthumb-interwork -O2
evidence: verified
date: 2026-12-23
---

A 100-instruction GBA object state handler: two heap handles resolved (`ldrh` offset plus base), a byte table lookup
(`ldr r1, =table; ldrb r2, [r0]`), an inlined animation setter, two byte flag ORs, and a `bhs`/`bls` three-way
compare of two words. Compiler: old_agbcc, `-mthumb-interwork -O2`.

Source changes and the app judge's scores (720 for the machine draft, 0 at the end):

- Typed records and a `static inline SetAnim` written from the assembly, a second pointer to the parameter: 335.
- `movs r4, #0x00` that nothing reads, before `ldrb; orrs; strb`: the byte OR is an inline helper with a zero XOR
  argument, `static inline void SetBits(Anim *a, u32 set, u32 x) { a->m10 = (a->m10 | set) ^ x; }`, called
  `SetBits(s, 8, 0)`: 335 -> 140. `(m & ~clr) | set` and `set | x` changed nothing.
- A dead `if (h & 0x10000) h = 0;` after the halfword offset load kept the load in the handle's register; alone it
  was far worse (3585) and the `do { } while (0)` fence search then brought it to 50.
- The table read through `u8 *p = (u8 *)table; p[obj->m5 * 12]`, with one-shot fences: 20.
- The last two rows, the compare's registers swapped (`ldr r0` / `ldr r1`): the handle address sat in r1, and
  global.c passed that preference through the target pointer (which dies at the compared load) to the loaded value
  (`-dg` shows `;; 146 preferences: 1`). Reusing ONE `u8 *p` for the handle's address and later for the table's
  address made it a global pseudo, so the preference vanished: 20 -> 0.

Failed: dropping the handle local (`target = D_handle;`, 40, the two address loads swap order); respelling the
compare (loads through locals, pointers, an inline helper, reversed operands: identical code or worse); explicit
fence depths on either loaded value.

The match relies on scaffolding (deep `do { } while (0)` fences, the dead test, the zero XOR, the reused pointer):
the program is unchanged, the original spelling is unknown.
