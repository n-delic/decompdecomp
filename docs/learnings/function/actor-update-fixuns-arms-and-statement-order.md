---
title: actor update fixuns arms and statement order
kind: function
compiler: sn-n64-281 -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64
evidence: observation
date: 2026-12-09
families: or_arm_split, unsigned_conversion_arms
---

What the function (or case) looked like and the exact compiler and flags:

An N64 overlay's puzzle-actor update (575 instructions, a 7-way state switch with a nested 15-way part switch, a
ticks loop of float clamps, and an effect it spawns and fades), SN64 GCC 2.8.1 with the flags above. The overlay is
linked without its KSEG0 bit: its literal pool and jump tables sit at 0x0020xxxx. The saved best (2160) spelled every
pool float as `*(const f32 *) ADDR` and wrote the three brightness-to-colour-byte conversions out by hand:
`if (!(K <= b)) t = (s32) b; else t = (s32) (b - K) | 0x80000000;` with `K` the ROM word holding 2^31.

The source change, and the measured result before and after (scores, the judge used):

fast_judge (the app's judge), each step on the previous one:
- `if (i != 4 || !p[0] || !p[1] || !p[2])` split into one `else if` per test (`or_arm_split`, found by prove_chain):
  2160 -> 2105; it also fixed the prologue's `$s6`/`$s7` exchange between the argument and a saved global.
- Each part arm: the pointer store before the global store, and `i++` after the call
  (`state->arm1 = m; G = m->room; state->sound1 = f(...); i++;`): 2105 -> 1925 (a 24-order grid).
- Case 0: the literal store `state->speed = K` right after the index store, before the angle computed from it:
  1925 -> 1705.
- Case 3: the speed read into a local in a `do { } while (0);` (one more weighted reference, so it outranks the
  clamp's literal in global.c: speed `$f2`, literal `$f3`): 1705 -> 1675. Scaffolding; no plain spelling found.
- Case 4's slow arm: the threshold literal named in a local set right after the previous angle is read, and that
  previous angle held in the `speed` local the fast arm uses (`speed = state->angle; mark = K; ...
  if (speed < mark && mark <= state->angle)`): 1675 -> 1410 -> 1385.
- The spawned effect: `pos.z` copied with `pos.x`/`pos.y`, and `unk10` before `unk14`: 1385 -> 725.
- Each conversion in its own block with `f32 b = state->brightness;` first: 725 -> 485 (the three load-order rows).
- The three conversions as `effect->red = (u32) state->brightness;`: exact. The app recorded the match. One site
  alone: 785; all three together: 0. decomp-repair `unsigned_conversion_arms` (PR 2848) writes the arms back as the
  cast for any limit spelling; `float_unsigned_conversion` only reads m2c's `2.1474836e9f`.

Of the 485, 450 were three relocation-rendering rows with identical linked bytes (`sw $v0, -0x15f4($s4)` against
`%lo(D_8005EA0C)`, and a `lui $v0, 0x8005` delay-slot copy); count real rows yourself on this game.

Failed experiments that would otherwise be repeated:

- The fade's tail (`state->brightness -= D[1]; if (state->brightness <= 0.0f)`): five spellings, all identical. Its
  `$f0`/`$f1` round only went away with the `(u32)` casts above it (the cast's expansion changes the block's
  quantities, hypothesis).
- Case 3 clamp: local copies of speed or the limit (1705-1785); only the loop weight moved it.
- With the session venv's Rust gateway, fast_judge said "the ROM has no bytes at D_002036B0" and scored 1350 for the
  exact source; `DECOMP_MCP_GATEWAY=off` (the Python linker) and the app's own checkout judged it 0.

What is controlled evidence and what is one function:

All of it is one function. The cast-versus-arms result is measured three ways (each site alone, all three, from two
pre-states).
