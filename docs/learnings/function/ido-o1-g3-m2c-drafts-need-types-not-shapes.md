---
title: IDO -O1 -g3 -mips1, m2c drafts stuck at 100-650 need types, not other shapes
kind: function
compiler: ido-7.1 -g3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: verified
date: 2026-12-21
---

Nine small functions of an N64 racing game (13-40 instructions) had saved bests of 200-1095 fitted to `-O2 -mips2`. Plain
C was exact at the first or second try once judged at the profile above (one also without `-g3`). The app recorded all
nine at 0. The saved bests score far worse there, so start from the target or m2c's draft, not from them.

What m2c's draft had wrong, each measured in the isolated judge at that profile:

- **A masked test of a value just stored to a `u16` local** (`t = E; v = t; if ((t & 0xFFFF) >= K)`; target `sll $t9;
  andi $t0,$t9,0xffff; slti; bnez; sh $t9` in the slot) is `v = E; if (v >= K)`. IDO masks the register it stores.
  With the globals below `u8`: 637 -> 532, then `reload_temp_inline` 0; the draft was 1072.
- **`extern s8` globals stored with 0xFF** emit `li -1`; the target's `li 0xff` says `u8`. All four together: 450 -> 0.
- **`s32` parameters read under `& 0xFFFF`** (target `andi $a0,$a0,0xffff` at entry, no spill) are `u16` parameters with
  no masks: 645 -> 220 -> 0. Masks folded into `argN &= 0xFFFF;` or `(u16) argN` stop at 160.
- **`&func_X + K + C` stored as a value** (`addiu $t8,$t8,%lo(func_X+K); addiu $t9,$t8,C`): the symbol starts at
  `func_X + K`; `extern char D_<that address>[]; ... D_ + C` keeps the second `addiu`. 450 -> 0. A cast of
  `func_X`, or a member of a struct laid over it, folds both constants into one (450); a pointer local is worse (800).
- **`d += 1; d[-1] = s[0]; t = s[1]; s += 1; } while (t != 0)`** is `*d++ = *s++; } while (*s != 0)` on typed `u8 *`
  parameters: 0. With m2c's `void *` parameter copied to a local it stalls at 410.
- **`return ret;` of a local never set** (`lw $v0,4($sp)` with no store) is in the original; the unused words around it
  size the frame, above or below `ret` as its offset says.

The compiler version is not settled by these: `ido-5.3` with the same flags was also exact on the four tried.

Failed: `volatile` locals and the condition's other spellings without `-g3` (530-1163 on the first case) were work at the
wrong flags.
