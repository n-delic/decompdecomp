---
title: IDO -g3 -O1: leftovers of a search under the wrong flags (a parameter copy, a literal address) are the last rows
kind: function
compiler: ido-7.1 -O1
evidence: verified
date: 2026-12-21
---

What the functions looked like and the exact compiler and flags:

- Two open functions of an N64 game whose saved C was tuned without `-g3`: a 26-instruction video-mode setter (saved 176)
  and a 116-instruction angle follower with float compares (saved 180). Rest of the flags:
  `-G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`.
- With `-g3 -O1` they scored 116 and 100: the order rows were gone, and each kept one thing the search had added.

What matched them (isolated judge, then an exact trial in the app, applied per function):

- The setter (`-g3 -O1 -mips2`; `-mips1` is exact too): stack rows, a frame 8 bytes too large and one extra `sw`. The saved C
  copied a parameter into a local (`arg1_late = arg1;`) to store it a second time. Storing the parameter itself both times
  is 116 -> 0 (`mirror_local_drop`). Typed as the video mode's record, `mode.fldRegs[0].yScale = arg1;
  mode.fldRegs[1].yScale = arg1;`, it is 0 too, and 280 without `-g3`.
- The follower (`-g3 -O1 -mips1`, `nop` after its loads): 20 register rows, every `$t` one step later than the target's
  (`$t8` where it has `$t7`, and so on). The saved C read a float global through its number, `*(f32 *) 0x8XXXXXXX`: IDO puts
  that address's `lui` in a temporary (`lui $t7; lwc1 $f6, x($t7)`), which shifts every later one, where a named global
  uses `$at` (`lui $at; lwc1 $f6, %lo(D)($at)`). `extern f32 D_8XXXXXXX;` read by name: 100 -> 0 (`absolute_address_symbol`).

What did not work, so nobody repeats it:

- The same global as an offset from the neighbouring symbol the disassembly prints (`sym + 0xC0`): 490. That name was not
  one the project's linker knew, and the address was built with `lui; addiu` in a temporary.

The rule to take away: a register shift that begins at one `lui` of a global is that global's spelling, not allocation.
After changing a function's flags, run the clean-up families on its saved C before writing any by hand:
`prove_chain.py` reached 0 on both in one step. Both families were in the library, so no new repair.
