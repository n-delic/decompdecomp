---
title: IDO -O2 fixed-point matrix to floats: punned words, and a frame that ends at the deepest local with a home
kind: function
compiler: IDO 5.3 -O2 -mips2 -G 0
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 46-instruction N64 leaf that joins the integer and fraction halves of a 16.16 fixed-point matrix and stores them as
floats (libultra's `guMtxL2F` loop, here with a second pointer 8 bytes on). The project's level is `-O1 -mips1`; this
function is IDO 5.3 `-O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul` (hoisted constants and `bnel` in the
target). The target has a 0x10 frame, stores the first word at `4($sp)` and reloads it, and stores the second at
`0($sp)` and never reloads it. The search had reached 1072 with a `volatile s32` first word.

The source change, and the measured result before and after (scores, the judge used):

The SDK's own shape, exact on its first compile (`fast_judge.py`):

```c
u32 *ai, *af; ...            /* two words of declarations */
u32 e1, e2;                  /* then the two words, then the rest */
...
e1 = (*ai & 0xffff0000) | ((*af >> 16) & 0xffff);
e2 = ((*(ai++) << 16) & 0xffff0000) | (*(af++) & 0xffff);
q1 = *(s32 *) &e1;
q2 = *(s32 *) &e2;
*p0 = (f32) q1 / 65536.0f;
*p1 = (f32) q2 / 65536.0f;
```

From the 1072 source, edits added up: words `u32` read back through a pun into their own `s32` 747; integer half first
in the `|` 42; pointers stepped inside the second word 2; the two words declared third and fourth 0. Taking one out of
the exact source: no separate `s32` 2590, operand order 715, steps as statements 40.

The last one is a frame rule. By how many words are declared above the pair (all of them kept in registers):

| words above | 0 | 1 | 2 | 3 | 4 | 6 |
|---|---|---|---|---|---|---|
| score | 2 | 12 | 0 | 14 | 2 | 2 |

Each declared word has its place in order, and the frame ends at the deepest local that has a home. So when only the
`addiu $sp` rows differ in an `-O2` leaf, move the locals whose address is taken up or down among the declarations;
`(frame - home - size) / 4` words belong above one.

decomp-repair rules: `ido_fixed_matrix_words_punned` does all of it in one child (1072 -> 0, and the best tuned under
`-O1`, 1927 at this profile, -> 0); `ido_addressed_pair_home_order` moves the pair alone (2 -> 0). Other frame sizes
are on the repair list.

Failed experiments that would otherwise be repeated:

- `for` or `do`, `!=` or `<`, the words in the inner block or the function's, `u32 *` or `s32 *` for the first pointer:
  identical instructions.
- `prove_chain.py --families all` on the source at 2, before the rules: 483 children, none better.
- A mask local for `0xffff0000` (an earlier agent): 1927. The compiler hoists the literal itself.

What is controlled evidence and what is one function:

The tables are controlled (one change at a time), in this one function. That uopt trims the frame to the deepest home
is inferred from them; IDO has no source here to confirm it.
