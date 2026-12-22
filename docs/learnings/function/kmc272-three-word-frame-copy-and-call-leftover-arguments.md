---
title: A three-word frame copy whose base and last word are the next call's "arguments" is a record copy (KMC GCC 2.7.2)
kind: function
compiler: KMC GCC 2.7.2 (gcc-2.7.2-kmc) -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 71-instruction N64 scene setup (`gcc-2.7.2-kmc`, `-G0 -mips3 -mgp32 -mfp32 -O2`, the function's own profile). The
target copies a 12-byte global into a frame buffer off one base register and fills the next call's delay slot with the
third store:

```
lui   $a1, %hi(SYM); addiu $a1, $a1, %lo(SYM)
lw    $v0, 0x0($a1); lw $v1, 0x4($a1); lw $a0, 0x8($a1)
sw    $v0, 0x20($sp); sw $v1, 0x24($sp)
jal   initAnimGroups
sw    $a0, 0x28($sp)
```

m2c (and the saved best, 515) wrote it as word reads through a pointer local, with `$a0`/`$a1` read as the call's
arguments: `a = src[0]; b = src[1]; c = src[2]; p[0] = a; p[1] = b; p[2] = c; initAnimGroups(c, src);`. cse folds the
constant base into each load (`lui $a0, %hi(SYM+8); lw $a0, %lo(SYM+8)($a0)`), so the base register disappears.

The source change, and the measured result before and after (scores, the judge used):

The game copied a record: `sp20 = SYM;` with `typedef struct { s32 v[3]; } Vec3i;` (or `*(Words3 *) p = *(Words3 *) src;`
on m2c's pointer locals), and the callee takes no arguments (`initAnimGroups();`, its matched C is `void (void)`). GCC's
block move keeps the address in `$a1` and the last word in `$a0`, which is all the "arguments" were. App judge
(`fast_judge`, then `compile_and_diff`): 515 -> 0.

| edit | score |
| --- | --- |
| saved best | 515 |
| record copy, call arguments kept (`initAnimGroups(sp20.v[2], SYM.v)`) | 160 |
| call arguments dropped, word copy kept | 755 |
| both | 0 |

decomp-repair rule `word_triple_record_copy` (#4180) offers both edits as one child, gated on the target's
`lw 0/4/8($r); sw; sw; jal f; sw` shape.

Failed experiments that would otherwise be repeated:

None beyond the two halves above. The pinned library (0.6.716) and the current one (0.6.1129) gave no child from
`word_block_copy`, `frame_array_block_copy`, `symbol_stack_block_copy` or `saved_word_block_copy` on this spelling
(they read `M2C_FIELD` stores or plain frame arrays, not word reads through a `src` pointer local feeding a call).

What is controlled evidence and what is one function:

One function. The general point (a call whose arguments are exactly a block move's base and last word, with the callee's
matched C taking none, is a struct assignment before an argument-less call) follows from GCC's `movstrsi` expansion and
is worth checking whenever `signatures.py` reports an `extra-argument-loaded` right after a word copy.
