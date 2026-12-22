---
title: A sound-effect list walk with halfword voice ids behind an integer global, a cursor-read head test and an s16 override (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

An N64 racing game's sound-effect starter (KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2`, 150 instructions). It walks
the active list through a `Node **` cursor (`lui $s0, %hi(list); addiu $s0, $s0, %lo(list); lw $v0, 0($s0)`). Each
node's voice id comes from a halfword table whose address is in a global (`lw %lo(G)`, `sll 1; addu; jal f; lh $a1, 0($v0)`).
The function then allocates a voice, stores its id back into the table and reads it again, and sets pitch, FX mix, pan
and volume. The volume is a call's result, or a non-zero `s16` override (`lh %lo(G)`), and is extended at the call
(`sll $a1, $s0, 16; sra`). The m2c draft scored 2235.

The source change, and the measured result before and after (scores, the judge used):

Measured with the app's judge (`fast_judge.py`, the function's own profile), one edit at a time on the m2c draft:
- the library's width families (`symbol_access_width`: the pitch table read as `f32`, not m2c's `char`; `raw_store_width`;
  `loaded_pointee_width`): 2235 -> 1335. prove_chain stopped there, with none of 826 children improving.
- `stopSfxById(arg0)`: m2c dropped the argument, which the target leaves in `$a0` (`passthrough_argument`): 1260.
- the loop's first voice-id read as `*(s16 *)`. Its index is a member read through a typed cast, and the `lh` sits in a
  `jal` slot, so `halfword_scaled_word_read` skipped it: 1060.
- the head test through the cursor, `pp = &G, (*pp != NULL)`: 755.
- the table as `((s16 *) G)[i]` at every site. After the store through m2c's integer sum `(i * 2) + G` the compiler
  loads `G` again; through a pointer subscript it keeps it in `$a0`: 550.
- the loop tail as `if (n->next != NULL) { continue; } return;`, for the target's `bnez` back to the loop head: 200.
- `extern s16` for the override, the volume local `s32`, and `(s16) vol` at the call. Each part alone is worse (the
  `s16` global alone grows the frame by 8; without the cast 300). Together: 0.
decomp-repair #4323 has the five rules. From the draft, a chain of library output alone reaches 0.

A typed rewrite from the assembly matched directly: a `Node { s16 slot; s16 id; Node *next; }` record, `s16 *` voice
table, `do { if ((*pp)->id == -1) goto found; ...; pp = &(*pp)->next; } while (*pp != NULL);`. Its guard had to be
`if (D == 0) { if (idx >= 0x5F) return; ...` with a plain `extern int D`. Written as `D == 0 && idx < 0x5F`, GCC made a
computed `and` of the two tests (`sltu; or; bnez`), 520. A `volatile` declaration of `D` was exact too, but it isn't
needed.

Failed experiments that would otherwise be repeated:

- `phantom_wide_local`, an unused `long long` copy of the parameter in the loop, moves the score (550 -> 200) by changing
  the layout. It is scaffolding, not the source. The loop-tail polarity is the real fix.

What is controlled evidence and what is one function:

One function. Each step was scored alone and in the chain above.
