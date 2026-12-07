---
title: split address symbol and float bits
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: observation
date: 2026-12-07
---

What the function (or case) looked like and the exact compiler and flags:

A 421-instruction actor setup task in an N64 game's overlay (KMC GCC 2.7.2, `-G0 -mips3 -mgp32 -mfp32 -O2 -g`): it
allocates the actor, copies a spawn record and a model's bounds into it, starts a sound and an effect object, then
loops forever on camera, aim, animation and lighting calls. The saved best was 7880 after 105 attempts. The target's
data references carry no `%hi`/`%lo` annotations in its split (the function was joined from two pieces), so every
global row shows as an "operand" row (`lui $v0, 0x8011` against `%hi(gCurrentTask)`) and costs 150 in the displayed
score even when the linked bytes agree: the score had a floor of about 4800 that said nothing about the remaining
work. The linked-bytes verdict is still exact once the code is.

The source change, and the measured result before and after (scores, the judge used):

`fast_judge.py` (the app's judge), each row on top of the one above:

| edit | score |
| --- | --- |
| saved best (with `D_800A_16D8`, a typo of an automatic name) | 7880 |
| `initTrackTiming(..., 0x1E, 0, 1)` in both arms (the target passes `1`, `$s5` only where cse knows `kind == 1`); `spawnEffectObject` with three `float` parameters given `0.0f` (`mtc1 $zero; mfc1 $a2`) | 6780 |
| `fx->mA4 = o->m68 + 25.6f;` before `fx->mA8 = 7.68f;` (both copies) | 5695 |
| `updateOrbitCamera` prototype with `float` parameters and float literals; the byte global read inline twice instead of one `float f` local | 5415 |
| the pointer `&c->m38` written at its two uses in the loop instead of an `fp` local set before the loop: loop.c hoists it into `$fp` after the getChainLinkValue call, where the target has it; the local put it before that call (and a `cam` local for the camera table, tried too, takes `$s4` from the spawn record pointer) | 5065 |
| `setSlotValueAndFlag(..., 0, 1536.0f)` with the prototype's last parameter `float`, where the draft passed `0x44C00000` to an `int` | 4800 (only symbol rows left) |
| `D_800A16D8` -> `gLinkedPair` (0x8009E928) | 0 |

The last row was the whole remaining difference: `lui $at, 0x800A; addu $at, $at, $v0; sw $s1, -0x16D8($at)` stores to
0x8009E928, and a hand decoding that dropped the low half's sign named `D_800A16D8` (0x800A0000 + 0x16D8). Every
spelling scored the same wrong-address row. decomp-repair `split_address_symbol_rename` renames an automatic symbol
whose address is that sign-dropped mirror (or the carry-less reading, 0x10000 away) of exactly one address the target's
raw pairs build, indexed accesses through `addu` included; `float_bits_call_argument` makes an `int` prototype
parameter `float` together with every call's float-bits literal there. Run on the states before each edit, they
propose exactly the edit (5065 -> 4800 and 4800 -> 0).

Failed experiments that would otherwise be repeated:

- Moving `cam = D_8011BD40;` and `fp = &c->m38;` to every position between the effect spawn and the loop (36
  orders): all 5235. sched1 moves a pseudo that crosses calls across calls, so the source position doesn't decide it;
  only having no user local for them does.
- Splitting the getChainLinkValue argument (`s4->m8 + 0x65`) into a local before or after `cam`: no change.

What is controlled evidence and what is one function:

One function. The float-bits rule (o32 passes a float after a non-float first argument in an integer register, so
`lui $aN, HIGH` before a call is a float constant to a `float` parameter) and the signed `%lo` are general; that the
`int` spelling changes the argument order is this function's measurement.
