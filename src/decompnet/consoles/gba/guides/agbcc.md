# Matching GBA code built with agbcc

agbcc is pret's rebuild of the GCC 2.95-era compiler most Game Boy Advance games used. The same release has
`old_agbcc` for some early games and `agbcc_arm` for ARM code. Typical flags are `-mthumb-interwork -O2`; the
project sets them, and every function is judged with them.

agbcc or old_agbcc
- Both are selectable: try_compiler(function, "old_agbcc") builds your C with the older one.
- The tell: changing or testing memory with a constant (`s->flags |= 0x80`, `if (s->flags & 4)`), old_agbcc puts
  the constant in a register first and then loads the memory (`mov r1, #0x80` before `ldrb r2, [r0, #4]`); agbcc
  loads first. Seen in the target, try old_agbcc before rewriting the C.
- old_agbcc refuses `-fprologue-bugfix`. On agbcc, that flag gives a function old_agbcc's prologue (no `push {lr}`
  in a function that branches but calls nothing), but not old_agbcc's order of constant and load. Where only the
  prologue differs, try agbcc with `-fprologue-bugfix` first.
- The SDK's sound engine is the usual case: pret's projects build it with old_agbcc. Tell the library by its
  structures (a player's status, tempo and fade fields; a track's flags and modulation fields) and its constants
  first.
- pret's projects build other SDK libraries with old_agbcc too, with other flags: the debug print library with
  `-mthumb-interwork` and no `-O`, and a few libc functions with `-O2` alone. Give try_compiler those flags as well.
- A match proves it for that function: suggest old_agbcc for it, or for the range the library fills, never for its
  neighbours by default. Most code around a library is the game's own, built with agbcc.

What moves the output
- Local declaration order and first use change register allocation. Reorder before rewriting.
- Narrow types: every `u8`/`s16` local or parameter gets truncation shifts after arithmetic; `int` locals don't.
  Match the shifts in the target by choosing types.
- Loop shape: `for`, `while` and `do {} while` produce different block layouts.
- `if (a) { if (b) }` against `if (a && b)`, early returns against one exit.
- Temporaries: introduce or remove one; reuse a variable for two values.
- Casts like `(u16)`/`(s32)` on subexpressions change when truncation happens.
- `register u32 x asm("r4")` pins a variable to a register; pret projects use it sparingly where nothing else works.
  Prefer natural code first.

Project conventions (pret style): `gSomething` globals, `sSomething` statics, `Task_*` callbacks, `FAKEMATCH` and
`NONMATCHING` markers for hacks. Look at how matched files in the project write similar code before inventing a
trick.

Calls into the BIOS use `swi`; the project wraps them (`CpuSet`, `LZ77UnCompVram`...): use the wrappers.
