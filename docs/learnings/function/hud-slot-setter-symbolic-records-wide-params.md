---
title: Absolute indexed records written as symbol fields, and every narrow parameter as a word with a narrow copy
kind: function
compiler: sn-n64-272-0001 -G0 -mips3 -O1 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-07
---

What the function (or case) looked like and the exact compiler and flags:

A 98-instruction N64 HUD setter in an overlay segment (`code_80222D60`), SN GCC 2.7.2 (`sn-n64-272-0001`), `-G0 -mips3
-O1 -mgas -meb -mhard-float`. Four parameters (`s8`, `u8`, `u8`, `s16`); a bounds guard `(u8) arg0 < 8`; reads of a
48-byte record table at `+0x18`, `+0x2C` and `[arg1]`, and two `u16` arrays indexed by `arg0`/`arg3`. The saved best
(335, many agents and ~200 variants) wrote every table access as an integer address (`*(s32 *)(0x8022874C + i * 48)`).

Three remaining row groups, and what fixed each:

1. `addu $at,$at,$idx` in the target, `addu $at,$idx,$at` in every integer-address spelling. The target's form is the
   assembler's `lw $a2, sym+off($idx)` macro expansion, so the source named a symbol: `racerSetupEntries[i].field`
   (a 48-byte struct; the `u16` arrays as symbols too). All four integer-address sites take the symbolic form.
2. The guard read `$a0` while the `s8` copy lived in `$s1`, and the prologue copied `$a0`, `$a1`, `$a2`, then `$a3` in the
   bounds branch's delay slot. Every parameter declared `s32` with a narrow local copied from it at the top
   (`s8 arg0 = arg0_in; u8 arg1 = arg1_in; ...`) and the guard on the incoming word (`(u8) arg0_in < 8`): the guard's
   `zero_extend` then reads the SI incoming pseudo (allocated to `$a0`, dead after the guard) instead of the QI copy.
   Widening only `arg0` put its copy after the other parameters' moves (body insns come after the parameter moves) and
   moved the `$s1` copy into the delay slot instead of `$a3`'s: all four parameters have to be widened at once.
3. The record base loaded before the index arithmetic, and `addu a0,a0(48*i),v0(base)`: a pointer local for the base,
   `b = (s32 *) racerSetupEntries; q = (char *) b + w * 48;` (the saved best already had it).

Measured (standalone judge, then `compile_and_diff`): 335 saved; symbolic records + base local + only `arg2` as `u8`
1600 (the score is inflated: see below); all parameters widened: 0, byte-identical, recorded matched.

The judge charged symbolic forms as wrong addresses. The target split names these data `D_8022874C_code_80222D60`
(splat's segment-suffixed automatic name), which the symbol table never resolves, so the target carried no relocation
there and every symbolic access of a candidate cost 150 while the linked bytes were identical. Prior agents measured
the right form (`D_8022874C` index) as 630 against 335 and dropped it. Fixed in `rom/match.py` (`_segment_suffixed`):
a suffixed name resolves to the address it spells when the instruction's own half agrees.

Failed experiments that would otherwise be repeated:

- Guard spellings on the `s8` parameter (`(u32)(arg0 & 0xFF) < 8U`, a `u32`/`s32`/`u8` temporary, `(u8)(s32) arg0`,
  K&R definitions): the guard still reads the QI copy or becomes `slti`/`sll;srl`.
- `s32 arg0_in` with an `s8` copy alone (others narrow): guard right, but the copy is scheduled after the other moves.
- A literal `(char *) 0x80228734` base: `lui; ori` instead of `lui; addiu`.

What is controlled evidence and what is one function:

One function. The parameter rule (a guard on the incoming word reads the argument register; body copies follow the
parameter moves) is GCC 2.7.2's parameter expansion and should hold for other SN/KMC 2.7.2 functions; the families are
`narrow_parameter_wide_copy` (all parameters at once) in decomp-repair.
