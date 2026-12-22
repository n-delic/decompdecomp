---
title: IDO -O1 -mips1 round of seven functions: SDK audio DMA callback, comparison order, narrow pre-increments, embedded assignments
kind: function
compiler: ido-7.1 / ido-5.3 -g3 -O1 -mips1
evidence: verified
date: 2026-12-22
---

What the functions looked like and the exact compiler and flags (one N64 racing game, rest of the flags
`-G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`; every saved best sat on `ido-7.1 -O2 -mips2` and
scored in the tens of thousands, so each was written fresh under the profile its code shows):

- A 153-instruction audio sample DMA callback (every local in its stack home, `nop` after each `lw`):
  `ido-7.1 -g3 -O1 -mips1`. It is the SDK's audio-manager `__amDmaCallBack` shape (walk the used list, take a free
  buffer, `alUnlink`/`alLink`, `osPiStartDma(&ioMesg[next++], OS_MESG_PRI_HIGH, OS_READ, addr, buf, 0x800, &queue)`,
  `return osVirtualToPhysical(buf) + delta;`), with the stack homes in declaration order from the top
  (`freeBuffer, delta, addrEnd, buffEnd, dmaPtr, lastDmaPtr`). Exact as first written: write SDK code from the SDK.
- A 190-instruction HUD arrow builder (`ido-7.1 -g3 -O1 -mips1`): 1802 with `T[++n] = 0x200;` (n `s16`), where ours
  kept `++n` in `$s0` (`sw $s0` in the prologue, frame 8 bytes larger) and stored the narrowed value; the target
  stores the unnarrowed sum and indexes with `sll 16; sra 16` of it. `n++;` and `T[n] = v;` on two lines: 651
  (`T[n += 1]` stays 1802 for a narrow counter, unlike a word counter). A whole-body `if (T[0] == 0) { ... }` as
  `if (T[0] != 0) { return; } ...`: 142 (the label after `return` makes the body reload the pointer local,
  `lw $t1, 0x2c($sp)`). Then `if (a < ++n)` -> `if (++n > a)` and `if (n < a)` -> `if (a > n)`: 0.
- A 246-instruction stick-to-steering table lookup (`ido-5.3 -g3 -O1 -mips1`, its file's other functions' profile;
  six local tables initialised from literals, rodata at the file's label): 440 with
  `for (j = 0; tab[j] < pad[i].x && j < 7; j++) {}`, register rows only; both loops' first conjunct mirrored
  (`pad[i].x > tab[j]`): 55; `if (A[i] != B[i])` as `if (B[i] != A[i])`: 0.
- A 267-instruction spline-length builder (`ido-5.3 -O1 -mips1`, scheduled, so no `-g3`): records of 10 bytes
  (`u8 t; s16 b, d, a, c;`; an `u32 : 8` bit-field made them 12), the `bgez`/`0x4F800000` unsigned fix-up before a
  `cvt.w.s` is `(f32)(u32)rec.t`; two 2-byte frame holes are unused `s16` locals between `f32 f;` and the record
  copies (scaffolding: reported). `k++, i++` in the `for` header with `i++` moved to the body's end: 120;
  `x = ((e2 - d) * f + (diff = c - c2)) / e;` as `diff = c - c2;` then `x = (diff + (e2 - d) * f) / e;`: 0.
- A 354-instruction fade handler (`ido-7.1 -g3 -O1 -mips1`): 630 with a byte store and its chain on two lines;
  `T[1].b = 0x40; T[1].r = T[1].g = T[1].b;` on one line (twice): 0 (`store_then_chain_fold` already does it).
- A 707-instruction layout initialiser (`ido-5.3 -g3 -O1 -mips1`), constant `f32` stores to 44-byte records:
  generated from the assembly (each `swc1` to `SYM[off / 44][off % 44 / 4]`), exact once two loop bounds read 8.
- A 723-instruction best-time table (`ido-5.3 -g3 -O1 -mips1`): 327 with `k += 7;` at the end of the loop body;
  `for (i = 0; i < 5; i++, k += 7)`: 0 (`loop_tail_step_into_for` already does it).

The source change, and the measured result before and after (scores, the judge used): as above, every score from
`fast_judge.py` (the app's judge-worker) under the stated profile, every final source an exact
`compiler_experiments` trial applied with `suggest`.

Failed experiments that would otherwise be repeated: `D[sp1E = sp1E + 1]` and `D[sp1E += 1]` for the narrow
counter (1802, unchanged); a `(s16)` or `(s32)` cast on the subscript (unchanged); ido-5.3 for the HUD builder (2243)
and ido-7.1 for the lookup (945) and the spline builder (1996); an `u32 : 8` bit-field for the unsigned conversion.

What is controlled evidence and what is one function: the three new decomp-repair rules
(`for_conjunct_operand_mirror`, `ido_narrow_preincrement_subscript_split`, `embedded_assign_sum_hoist`) each
reproduce their step from the C before it (controlled); the frame holes and the profile choices are one function each.
