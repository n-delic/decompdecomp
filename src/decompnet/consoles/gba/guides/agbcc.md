# Matching GBA code built with agbcc

agbcc is pret's rebuild of the GCC 2.95-era compiler most Game Boy Advance games used. The same release has
`old_agbcc` for some early games and Nintendo's sound and flash code (`try_compiler` can use it, per function or
address range) and `agbcc_arm` for the functions built as ARM code (their ranges are set when the game is split).
Typical flags are `-mthumb-interwork -O2`; the project sets them, and every function is judged with them. When C looks
right but won't match, `search_flags` tries -O1/-O3/-Os, thumb interwork on or off, `-fprologue-bugfix` (agbcc only),
`-fomit-frame-pointer` (agbcc_arm) and a few GCC options; agbcc refuses the scheduling switches
(`-fno-schedule-insns2`) other GCCs take.

What moves the output
- Local declaration order and first use change register allocation. Reorder before rewriting.
- Narrow types: every `u8`/`s16` local or parameter gets truncation shifts after arithmetic; `int` locals don't.
  Match the shifts in the target by choosing types.
- Loop shape: `for`, `while` and `do {} while` produce different block layouts.
- `if (a) { if (b) }` against `if (a && b)`, early returns against one exit.
- Temporaries: introduce or remove one; reuse a variable for two values.
- A constant the target loads before a call into a pushed register (`movs r5, #0` ... `bl` ... `strb r5`) is a local
  assigned before the call.
- A byte mask derived from the constant stored just before (`movs r0, #0xf` ... `subs r0, #0x12`) can be a bit-field
  clear after a store through a struct member; a plain `*p &= -3` narrows the mask to `movs r0, #0xfd`.
- Casts like `(u16)`/`(s32)` on subexpressions change when truncation happens.
- `register u32 x asm("r4")` pins a variable to a register; pret projects use it sparingly where nothing else works.
  Prefer natural code first.

Project conventions (pret style): `gSomething` globals, `sSomething` statics, `Task_*` callbacks, `FAKEMATCH` and
`NONMATCHING` markers for hacks. Look at how matched files in the project write similar code before inventing a
trick.

Calls into the BIOS use `swi`; the project wraps them (`CpuSet`, `LZ77UnCompVram`...): use the wrappers.
