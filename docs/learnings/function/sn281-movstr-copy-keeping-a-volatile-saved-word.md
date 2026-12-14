---
title: sn281 movstr copy keeping a volatile saved word
kind: function
compiler: SN GCC 2.8.1 (sn-n64-281) -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64
evidence: verified
date: 2026-12-14
---

What the function (or case) looked like and the exact compiler and flags:

A 25-instruction N64 leaf, SN GCC 2.8.1 `-G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64`. It copies a
0xA0-byte record from its second argument onto its third (a global when the third is NULL), keeps the destination's
word at +4, and returns the destination. Target: `bnez $a2` with the 8-byte frame in its slot, `move $a3,$a2`,
`move $v1,$a2`, `lw $v0,4($a2); sw $v0,0($sp)`, the `movstrsi` loop through `$t0..$t3` (10 turns, no rest), then
`lw $v0,0($sp); sw $v0,4($a3); move $v0,$a2`.

The source change, and the measured result before and after (scores, the judge used):

```c
typedef struct { s32 w[40]; } RecA0;
RecA0 *f(s32 arg0, RecA0 *src, RecA0 *dst) {
    RecA0 *p;
    volatile s32 saved;
    if (dst == NULL) dst = &D_global;
    p = dst;
    saved = p->w[1];
    *p = *src;
    p->w[1] = saved;
    return dst;
}
```

Saved best (m2c goto loop of word copies with a `volatile sp0`) 465 -> 0 (fast_judge, then the app's judge:
byte-identical). Each piece is needed:
- the struct assignment is the only way to get `movstrsi`'s `$t0..$t3` loop;
- `volatile` puts the kept word in `0($sp)` (a plain `s32` stays in a register: 145 with volatile and no `p`,
  more without);
- the second pointer `p` is the target's `$a3`: storing back through `dst` itself scored 145 (`move $a3,$a2` missing);
  taking `&dst->w[1]` into an `s32 *` first scored 350.

Failed experiments that would otherwise be repeated:

- No local `p`: 145. `s32 *f = &dst->w[1]; saved = *f; ... *f = saved;`: 350. Non-volatile saved word: no frame.
- `chunk_loop_struct_assign` (decomp-repair main) proposes nothing on the m2c goto-loop shape with a kept word.

What is controlled evidence and what is one function:

One function, verified by the app's judge. A twin (a 0x1C4-byte record, same kept word at +4) is the case for the
decomp-repair family `saved_word_block_copy`. The `volatile` is scaffolding-like but is the only spelling found
that spills the kept word.
