---
title: IDO 5.3: a parameter's self-update written as += (operand order of the add)
kind: function
compiler: ido-5.3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-16
---

What the function (or case) looked like and the exact compiler and flags:

A 64-instruction N64 text helper (IDO 5.3 `-O1 -mips1 -G 0`): if the font record's first word is zero it returns 0;
otherwise it maps a character byte through a table, calls a twelve-argument drawing routine with the glyph's row,
width and position, and returns the x position (a parameter) advanced by the glyph's width,
`arg2 = arg2 + *(s16 *)((s8 *)(arg1 + D[arg4] * 2) + 4); return arg2;`. The saved best scored 40: eight register rows
in the tail, `addu $t5, $t9, $t4` (width first) where the target has `addu $t5, $t4, $t9` (the parameter first), and
the field address `addu $t8, idx*2, arg1` where the target has `addu $t8, arg1, idx*2`, with three temporaries one
register round.

The source change, and the measured result before and after (scores, the judge used):

`arg2 = arg2 + E;` written `arg2 += E;`: 40 -> 0 (`fast_judge.py`, then the app's `compile_and_diff`: matched). The
one edit, applied to the saved best (which still held search scaffolding: a dead copy of the call after the return and
an `^ (x * 0)` term), matched as well; the scaffolding did not matter. Its matched siblings (the same helper over a
string, in a do-while) all wrote `arg2 += ...`.

The same update in other spellings, with the clean call:
- `arg2 += ((s16 *)((s8 *) arg1 + 4))[D[arg4]];` 0
- `arg2 += *((s16 *)(((s8 *)(arg1 + D[arg4] * 2)) + 4));` 0
- `arg2 = arg2 + ((s16 *)((s8 *) arg1 + 4))[D[arg4]];` 5
- `arg2 = arg2 + *(s16 *)(arg1 + D[arg4] * 2 + 4);` 40

So under IDO 5.3 `x += e` and `x = x + e` are different code: the compound form loads `x` after `e` and makes it the
add's first operand. This is read from the output, a hypothesis about ugen's expansion, not checked in a compiler
source (IDO has none).

Failed experiments that would otherwise be repeated:

`prove_chain.py --families all` (library 0.6.716) judged all 235 children of the saved best and none improved:
no family offered the compound form for a plain variable (`deref_compound_store` covers only a place behind a pointer;
`add_assign_operand_order` goes the other way, `p->f += e` to `p->f = e + p->f`).

What is controlled evidence and what is one function:

One function; the edit alone, on the saved best and on a clean rewrite, both measured. decomp-repair
`self_assign_compound` (Rust) offers `x = x OP e;` and the commutative `x = e OP x;` as `x OP= e;` for a plain local
or parameter, one statement at a time and all at once.
