---
title: A masked halfword global halved as G / 2 keeps its shift pair in a register of its own
kind: finding
compiler: sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: verified
date: 2026-12-11
---

What the function (or case) looked like and the exact compiler and flags:
A 379-instruction N64 menu tick (SN GCC 2.7.2, `sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float`). It adds a
step to an `s16` global, masks it to 0..63, sets a flag when it is under 0x20 and halves it for a fade. The target:
`andi $v0,$v0,0x3f; sh $v0,G; sll $a0,$v0,16; sra $v1,$a0,16; slti $v0,$v1,0x20; beqz; srl $v1,$v1,1`. The saved
best (`G = x = G & 0x3F; x <<= 16; t = x >> 16; if (t < 0x20) {..} t = (u32)t >> 1;`) scored 10: the shift went
into the masked value's register (`sll $v0,$v0,16`), because `x <<= 16` reuses x's pseudo.

The source change, and the measured result before and after (scores, the judge used):
The app's judge (`fast_judge.py`, then `compile_and_diff`): `G &= 0x3F; if (G < 0x20) {..} t = G / 2;` is exact
(10 -> 0). The masked-store spelling does not matter (`G = x = G & 0x3F;` or `x = G & 0x3F; G = x;` with the same
test and division: 0 too); the global test and the signed division are what matter. decomp-repair
`masked_halfword_global_halve` writes it from the saved best's shape.

Why (from the `-da` dumps; the cse step is a hypothesis, not traced line by line in cse.c): any fresh pseudo P for the
shift (`t = (s16)x`, `y = x << 16; t = y >> 16`, an `s16`/`u16` local, `t = G;` read back) is folded by combine into
`move $v1,$v0`, since combine knows the masked value's nonzero bits (score 300). The signed `/ 2` expands to
`(t + ((u32)t >> 31)) >> 1`; cse, following the branch into the join, writes the `>> 31` term on P, so P is still live
at the `sra` and combine cannot fold the pair (`can_combine_p`/`try_combine` would need P dead there). P is then a
global pseudo live into the join, so global.c gives it neither the masked value's `$v0` nor the result's `$v1`: `$a0`.
In the join combine drops the `>> 31` term (P's sign bit is known clear) and makes the `sra` an `srl`. Checked by
experiment: `D_801E0634 |= y` on a separate `y = x << 16` (P live into the if-body) also gave `sll $a0; sra $v1`.

Failed experiments that would otherwise be repeated:
`t = (s16)x`, `(x << 16) >> 16`, a copy local, `s16`/`u16` locals, the store after the shift, `c1` (a later
variable) as the shift temp, `t = G;` read back with `(u32)t >> 1`: 300 (folded to a move). `t = G;` with `t /= 2;`:
200 (`sra` for `srl`: the test reads t, so the join's `t >> 31` is not written on P). `(u32)G >> 1`, `G >> 1`: 260-266
(the pair kept but the halving combined into `srl P, 17`). Halving before the branch: 325-505.
`prove_chain --families all` over 1111 children found nothing below 10.

What is controlled evidence and what is one function:
One function; the 33-variant grid (mask spelling x test spelling x halving spelling) is controlled: only
`if (G < 0x20)` with `G / 2` matched, under all three mask spellings.
