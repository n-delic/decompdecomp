---
title: Open libultra functions are exact as their own file's unit - keep initialised data and statics as definitions
kind: finding
compiler: ido-5.3 -O1/-O3 -mips2, -O2 -mips1/-mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: verified
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:

About 40 open libultra functions of one IDO N64 game, 7 to 518 instructions, saved scores 235 to 10927: device manager
threads, controller pak and EEPROM routines, the MIDI sequence players' voice handlers, a `printf` field formatter. The
library is about release 2.0I. Levels by directory, all `ido-5.3` with the flags above: io and os `-O1 -mips2`, the motor
file `-O2 -mips1` (a `nop` after loads), gu `-O2 -mips2`, audio and libc `-O3 -mips2`.

The source change, and the measured result before and after (scores, the judge used):

The reference source of the file, compiled as one unit with the neighbours the function depends on, project names mapped
in. All 0 in the linking judge and recorded by the app. What decided it:

- **Several stores sharing one `lui $at`** (`sw $t2, 0($at); sw $t3, 4($at); ...` to a manager record): as1 shares the high
  half across a 16-byte group only for data defined with an initialiser in the unit. `Mgr D = { 0 };` 0, a tentative
  `Mgr D;` 200, `extern Mgr D;` 500. The same holds for `static` message records: 2800 as `extern`, 0 as `static`.
- **A helper that reads `$t2`/`$t3` or writes `$s6` without saving it** is a `static` function of a `-O3` file, not assembly.
  Exporting it changes its registers (355 against 0 on a 26-instruction character writer).
- **A lone `jr $ra; nop` after such a function** is the empty body IDO leaves for a `static` function it inlined
  everywhere. Split it off; as an empty `void f(void) {}` it matches.
- **A caller that inlines an exported helper**: keep that helper in the unit as `static` (2963 -> 0).
- **Nops missing before an `-O1` epilogue**: the file's preceding function belongs in the unit.

Failed experiments that would otherwise be repeated:

- The unit is refused when a second exported body belongs to a set-aside function: make the entry `static`, as the
  library's file has it. It is also refused with more than
  `compiler_context.MAX_FUNCTIONS` (16, formerly 4) bodies: turn an exported one into its prototype.
- `ido-7.1` ties at 0 on many small functions but is 370 to 5195 off on the large `-O3` ones. Use `ido-5.3`.
- Some bodies are older than any build of the reference source: a buffer clear over 16 words rather than 15, no
  initialised check in the motor file, `address > 0x40` tested first in the EEPROM calls. Read those from the assembly.

What is controlled evidence and what is one function:

The initialised/tentative/extern and static/exported comparisons change one thing in an exact unit and were judged on two
manager files and one character writer. The level per directory is read from one game's library.
