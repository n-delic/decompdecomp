---
title: One float distance variable across two loops, and call arguments staged before a flag store (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 269-instruction N64 sound-zone updater (KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2`). It has two `s16`-counted loops.
Each computes `dx`, `dy`, `dz` from the parameters `>> 7` minus a record's coordinates and compares
`(f32) (dx * dx + dy * dy + dz * dz)` with a radius converted from a record word. Inside the radius, the first loop starts a
zone's sound (`playMenuSound(tab[zone].startSound)`), sets a slot flag and counts it. Outside, it stops the sound. The second
loop does the same with a volume `(radius - dist) / radius` passed to one of two sound calls. The second loop's record type
is the matched neighbour's `IndexedRow` (`D_800F8C18[]`, 0x18 bytes). The racer byte is `extern s8 X[][0x2C8]`, read as
`X[currentRacerIndex][0]`, as other matched functions declare it.

The source change, and the measured result before and after (scores, the judge used):

The saved best (an m2c draft) was 5596.
1. A typed rewrite from the target: records for both tables, a `ZoneSlot { u8 zone; u8 active; }` pair array, `for` loops and
   the `&&` chains. It scored 850 with the racer byte as `X[idx * 0x2C8]`, whose base loop.c hoists into `$s5`, and 335 with
   `X[][0x2C8]`.
2. 335 -> 185 -> 35: in the target each sound call loads its argument (`lhu $a0`) before the flag store, and the store fills
   the `jal`'s delay slot. Inline, the store came first and the load filled the slot. Staging the argument in a local before
   the store fixed this. The two calls need a local each (one shared local: 150 to 360 depending on the other site). A
   block-local `{ s32 arg = tab[z].m; flag = 1; f(arg); }` compiles the same as a `u16` or `__typeof__` local
   (decomp-repair `call_member_argument_before_flag_store`).
3. 35 -> 0: only loop 2's float registers differed: radius, distance and volume were `$f2`/`$f0`/`$f0` where the target has
   `$f4`/`$f2`/`$f0`. Fourteen spellings of loop 2's float code compiled identically, among them inline radius, no distance
   local, the sum as an `int` local, volume in two steps, every declaration order and the callees' return types. The greg dump
   gave the cause. The `sub.s` temporary is block-local in `$f0` while radius is live, so radius avoids `$f0`. Radius and
   distance tie at priority 0.857, and radius (the lower pseudo) is allocated first. The fix was the same `f32 dist` variable
   in loop 1, which had the conversion inline: `dist = dx * dx + dy * dy + dz * dz; if (dist < (f32) tab[zone].r && ...)`.
   One pseudo now spans both loops. The hypothesis is that its conflicts with loop 1's temporaries move it off `$f0` and
   it is then allocated ahead of radius. This was not read from a dump of the matched source. Byte-identical in the app's
   judge (decomp-repair `float_conversion_shared_variable`).

From the 335 state the two rules chain to 0 with no hand edit. prove_chain with `--families all --max-judged 0` from the
35 state judged all 1372 children and found no step.

Failed experiments that would otherwise be repeated:

- With one shared `snd` local in both loop-1 calls, the score was worse than with one call staged (185). Each call needs its
  own local or block.
- Loop 2's float spellings and the callee return types (`f32`/`void`/`s32`) compiled identically (grid.py printed the
  invariance hint). The cause is a value outside loop 2.

What is controlled evidence and what is one function:

One function. Every score is from the app's judge (fast_judge, confirmed by `compile_and_diff`). The allocation account (the
block-local `sub.s` temporary in `$f0`, the 0.857 tie) is read from this function's `-dl -dg` dumps through passes.py and
explain_regs.py. It is not a controlled small program.
