---
title: IDO -O1 reloads a local stored through one union member and read through another (sw; lw of the same slot in one block)
kind: finding
compiler: ido-7.1 -g3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: observation
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

- A 229-instruction HUD digit drawer in an N64 game, `ido-7.1 -g3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm
  -Wab,-r4300_mul -woff 649,838,712`, stuck at 905 with every instruction right but the order around two `%` results.
- The target stores a remainder and loads it straight back in the same block: `mfhi $t8; sw $t8, 0x18($sp);
  lw $t0, 0x18($sp); nop; or $t1, $t9, $t0`, then indexes a table with `$t0`; the last digit likewise
  (`mfhi $t8; sw $t8, 0x1c($sp); lw $t9, 0x1c($sp)`). Plain locals forward `$t8` and store it later.

The source change, and the measured result before and after (scores, the judge used):

- The two digit locals as `union { u32 u; s32 s; }`, each value stored through one member and read through the other:
  `sp18.u = sp18.u % 10; if ((sp1C.s | sp18.s) != 0) { v = T[sp18.s]; ... }` and `sp1C.s = (s16) F % 10; v = T[sp1C.u];`.
  905 -> 45 (registers only), then `sp1C.s` in the `or` (its first read after `sp1C.u` was stored): 0, fast_judge and
  the app's judge (exact `compiler_experiments` trial, saved for this function only).
- Why, as far as the experiments show: -O1's register cache forwards a stored value only to a read of the same data
  type, so the other member's read goes back to memory; the block is not split, so the scheduler still moves the
  reload's neighbours (`lw` of the other local before `ctc1`) as the target has them. The union's divu/div choice follows
  the member's sign as usual.

Failed experiments that would otherwise be repeated:

- `volatile` on one or both locals: 980 / 1645 (it also reloads where the target forwards, before the `divu`).
- `*(s32 *)&x` reads: 1010 (the address is taken with an `addiu`, and the second read still forwards).
- s32/u32 retyping, casts at the reads, `%=`, embedded and comma assignments, a struct local: 905 or worse
  (up to 4095); an array local 3605; block scopes 1065.
- An unreferenced label before the `if`: the reload appears but the block boundary stops the scheduler (520;
  365 with one label), so a label is the wrong reason for a reload the scheduler moves across.

What is controlled evidence and what is one function:

- One function. The diagnostic that separates it from a block boundary (label: same instructions, wrong order; union:
  exact) is worth trying first when a `sw; lw` pair of one slot sits inside a block the scheduler clearly reordered.
  Queued for the permuter as repair request 1797946955-0c9f (choosing the locals needs the target's slot pairs).
