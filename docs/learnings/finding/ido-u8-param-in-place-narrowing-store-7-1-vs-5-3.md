---
title: IDO 7.1 narrows a u8 parameter in place and as1 stores the raw register; IDO 5.3 narrows into a temporary that the byte store and every other use share (`andi $t6, $a1, 0xff; sb $t6`)
kind: finding
compiler: ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: controlled
date: 2026-12-23
families: [cast_byte_sum_member_read]
---

What the function (or case) looked like and the exact compiler and flags:

An 8-instruction N64 setter in a project whose default is `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm
-Wab,-r4300_mul -woff 649,838,712`: it reads a record's byte at +4, stores a `u8` parameter there and returns whether
it changed.

```asm
sw   $a1, 0x4($sp)
lbu  $t7, 0x4($a0)
andi $t6, $a1, 0xFF
sb   $t6, 0x4($a0)
xor  $v1, $t6, $t7
sltu $t8, $zero, $v1
jr   $ra
andi $v0, $t8, 0xFF
```

Under 7.1 it sat at 5 for 264 attempts and about 900 variants: every compile stored `sb $a1` where the target stores
the masked `$t6`.

The rule (read from ugen's listing, `-Wc,-l,func.s`, and from as0 + as1 run by hand on edited listings with the
compile's own options, `-O2 -mips2 -G 0 -r4300_mul`; `cc` on a `.s` adds `-noglobal`, which turns the as1 steps below off):

- **IDO 7.1's ugen narrows a register-allocated `u8` parameter in place** right after its home store:
  `sw $5, 4($sp); and $5, $5, 255`. as1 then deletes that `and` when every use ignores the high bits (a byte store,
  another `& 0xFF`), so the store becomes `sb $a1`, and a mask written for the other use stays a separate
  `andi $t6, $a1, 0xff` that the store never reads. Written to share it (`p[4] = arg1 & 0xFF` beside `(arg1 & 0xFF) ^ x`)
  uopt makes the mask a common subexpression and colours it into `$a2`, never a `$t` register (score 30).
- **IDO 5.3's ugen narrows into a fresh temporary and moves it back**: `and $14, $5, 255; move $5, $14`. as1 propagates
  the copy, so the store and the xor both read `$t6`: exactly the target, from the natural C
  (`s32 diff = arg1 ^ p->b; p->b = arg1; return (diff != 0) & 0xFF;`).
- Fed to as1 by hand: `and $14,$5,255; lbu $15,4($4); xor $3,$14,$15; sb $14,4($4)` assembles to the target;
  `and $5,$5,255; ...; sb $5` to `sb $a1`. So the tell is `andi $tX, $aN, 0xff` (after `sw $aN` to the parameter's home)
  whose `$tX` a byte store reads: no 7.1 spelling gives it, `ido-5.3` with the same flags does.

The second row under 5.3 was the xor's operands (`xor $v1, $t7, $t6`): with the byte read as `*((u8 *)arg0 + 4)` (or
`((u8 *)arg0)[4]`) IDO's ucode puts the load first whichever way round the C is written (`uxor{cvt(ilod)}{cvt(param)}` in
the `ido-5.3-listing` build's `-Wo,-zdbug:6` table); a record member read keeps the written order. Only the read needs it.

The source change, and the measured result before and after (scores, the judge used):

- 7.1 saved best (`(arg1 & ((0, 0xFFu)))` and a 64-bit mask on the return): 5. The same C under 5.3: 5 (the xor row).
- 5.3, `typedef struct { u8 pad[4]; u8 b; } S;` with `s32 diff = arg1 ^ arg0->b; arg0->b = arg1; return (diff != 0) & 0xFF;`:
  **0** (fast_judge, then the app's `compiler_experiments` trial, applied with `suggest(trial_id)` as a per-function profile).
  `((struct { u8 pad[4]; u8 b; } *)arg0)->b` for the read alone is 0 too; that is the decomp-repair rule
  `cast_byte_sum_member_read` (RetroReversing/decomp-repair#4758), which makes it from the cast-sum C in one child.
- The return under 5.3: `(diff != 0) & 0xFF` and `& 0xFFFFFFFFFFFFFFFF` give `sltu $t8; andi $v0, $t8`; a plain
  `diff != 0` gives `sltu $v0; andi $t8, $v0; move $v0, $t8` (10 more).

Failed experiments that would otherwise be repeated:

Under 7.1, all at 5 or worse: storing `arg1 & 0xFF` or a shared mask (the CSE goes to `$a2`, 30), a `u8`/`u32`/`s32`
copy (15-30), the assignment's value `(p[4] = arg1) ^ old` (cfe reloads the byte and as1 forwards it, `sb $a1`),
storing then re-reading the field (25), `register`, K&R parameters, an address-taken parameter (`lbu $t7, 7($sp)`
instead of the `andi`: ugen caches the home load but as1 does not forward `sw` to a narrower `lbu`), `-O1`, `-g3`.

What is controlled evidence and what is one function:

The two ugen narrowing shapes and the as1 outcomes are controlled (listings and hand-fed as1 on one function's code,
both compilers). The exact match is one function. Several older entries
(`ido-53-u8-param-delay-slot-mask.md`, `ido-53-u8-param-pre-prologue-mask.md`) saw the same `andi $t6, $aN, 0xff`
tell in branch slots; this one names the mechanism and the straight-line form.
