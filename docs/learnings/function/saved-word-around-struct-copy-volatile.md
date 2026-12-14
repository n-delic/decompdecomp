---
title: A block copy that keeps one destination word is a struct assignment between a volatile save and restore
kind: function
compiler: sn-n64-281 -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64
evidence: verified
date: 2026-12-14
---

What the function (or case) looked like and the exact compiler and flags:

A 26-instruction N64 function (SN GCC 2.8.1, the flags above) copies a 0x1C4-byte record from its second
argument onto its third, which defaults to a global when NULL, and keeps the destination's word at +4. The target
is GCC's `movstrsi` expansion (a 16-byte loop through `$a3`/`$t0`/`$t1`/`$t2`, `addiu $a0, $a1, 0x1c0` as the end,
then one rest word) inside an 8-byte frame: `lw $v0, 4($a2); sw $v0, ($sp)` before the loop and `lw $v0, ($sp)`
after it. The saved best was m2c's goto loop of word copies with search fences, at 455.

The source change, and the measured result before and after (scores, the judge used):

```c
typedef struct { s32 w[0x71]; } Blk;
Blk *f(s32 arg0, Blk *src, Blk *dst) {
    volatile s32 save;
    if (dst == NULL) dst = &D_8007F218;
    save = dst->w[1];
    *dst = *src;
    dst->w[1] = save;
    return dst;
}
```

455 -> 0 (fast_judge, then the app's compile_and_diff). The struct assignment alone, with a plain `s32 save`, is 850:
the kept word stays in a register and the frame disappears; the `volatile` is what puts it in the stack slot. Both
edits are needed together. decomp-repair `saved_word_block_copy` offers the combined child (and the plain-save one)
from the saved best; its first child scores 0.

Failed experiments that would otherwise be repeated:

Earlier agents' word-temporary loops (2405, 1935), a volatile save with a hand-written word loop (1895), and the
machine draft at -O1 (1890): no spelling of the loop gives `movstrsi`'s registers. Existing families
`chunk_loop_struct_assign`, `block_move_struct_assign`, `cursor_block_loop_struct_assign` and
`word_loop_struct_assign` gave no child on this best (goto loop, kept word).

What is controlled evidence and what is one function:

One function. The frame-slot reading of `volatile` (a local stored and reloaded around a call-free block) is the
general GCC behaviour; the movstrsi shape is the compiler's for any struct assignment of 16 bytes or more.
