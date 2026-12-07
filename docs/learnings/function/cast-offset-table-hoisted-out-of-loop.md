---
title: A table read as ((T *)((u8 *)G + K))[i] is hoisted out of a loop; G's member array is not (7469 -> 0)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: verified
date: 2026-12-07
---

What the function (or case) looked like and the exact compiler and flags:

A 246-instruction task in an N64 game's overlay slot (KMC GCC 2.7.2, `-G0 -mips3 -mgp32 -mfp32 -O2 -g`): it copies a
0x34-byte argument record onto its stack, spawns an object and an optional effect, then loops until a callee says
stop, moving an attached effect to the object's position plus a per-index offset from a `Vec3` table that starts
0x6C bytes into an address-named symbol. The target reads that table inside the loop each time:
`lui $at, %hi(G+0x6c); addu $at, $at, idx*12; lwc1 %lo(G+0x6c)($at)`.

The source change, and the measured result before and after (scores, the judge used):

Measured with the app's judge (`fast_judge.py`, then `compile_and_diff`):
- saved best 7469; reading every member through one `TaskArgs *p = &a;` set before the first guard (the target keeps
  `&a` in `$s0` and reads `4($s0)` for each index), storing the object through `*(gCurrentTask + 0x24)` (the saved
  best stored into it), and copying the first vector field by field with the index re-read: 2775.
- the table written `((Vec3x *)((u8 *)func_80123014 + 0x6C))[p->idx].x` instead of `func_80123014[p->idx + 9]`
  (whose relocations named `func_80123014` instead of `+0x6c`): 1787. The loop optimizer hoisted the cast address
  into `$s4` (`lui; addiu` before the loop, a fifth saved register, frame 0xA0 instead of 0x88).
- `extern struct { u8 pad[0x6C]; Vec3x v[1]; } func_80123014;` and `func_80123014.v[p->idx].x`: 565. A member of a
  global is a folded constant address, so each read stays `lui/addu/lwc1 %lo(G+0x6c)` and nothing is hoisted.
- a raw `lui 0x8012; addiu 0xab0` address stored into the effect: `(void *)0x80120AB0` gives `lui; ori` (an integer
  constant), `releaseLinkedEffect + 0x20` (an `extern u8 releaseLinkedEffect[]` at a nearby symbol) gives
  `lui; addiu` with a relocation the linker resolves to the same bytes: 0, matched in the app.

The decomp-repair family `cast_offset_member_array` makes the third step.

Failed experiments that would otherwise be repeated:

`func_80123014[p->idx + 9]` (the index form) kept the loads in the loop but folded the 9 into the index
(`addiu $v1, $v1, 9` per read) instead of into the relocation.

What is controlled evidence and what is one function:

One function; the hoist versus fold difference between a cast offset address and a member of a global is the
compiler's loop-invariant motion and should hold for any loop reading such a table under GCC 2.7.2 -O2.
