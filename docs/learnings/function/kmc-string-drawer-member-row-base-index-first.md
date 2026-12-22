---
title: A string drawer's glyph range row held in a base local and summed index first (KMC GCC 2.7.2)
kind: function
compiler: KMC GCC 2.7.2 -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

An N64 racing game's string drawer (225 instructions, KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2`, the project's
profile, unchanged). It walks a byte string (two-byte characters after a leading 0xFF), handles space and newline,
searches the font's glyph ranges (`Font` 0x10 bytes with a `GlyphRange *` at 0xC, `GlyphRange` 0x14 bytes,
`GlyphSpan` 8 bytes), reloads the texture when the range changes and draws each glyph. The saved best was m2c's
gotos-only draft ("Flowgraph is not reducible") at 2752 with a frame 16 bytes too small.

The source change, and the measured result before and after (scores, the judge used):

App judge (`fast_judge.py`, confirmed with `setup.py try`):
- A rewrite from the target: `for (i = 0; str[i] != 0 || (wide && str[i + 1] != 0); i += step)` (the `||` is what
  made the flowgraph irreducible for m2c), typed records, the range search as a `for` with `goto notfound` and a
  `retry:` label inside `if (idx >= font->count) { notfound: idx = 0; retry: ch = 0x16; }`: 2752 -> 640, frame right.
- The advance `x += g->w - g->x + font->gap + 1;` as `x += g->w - g->x + 1 + font->gap;` (the target adds
  `gap + 1` as one term): 640 -> 305 (`reassociate` has this regrouping but refuses the chain: members named like
  locals; on the repair list).
- `str = arg0;` moved from before the `if (*arg0 == 0xFF)` into its else arm: reorg then fills the `bne` slot with
  it from the branch target, as the target does: 305 -> 285 (`overwritten_init_arm_sink`).
- The first texture call reading `font->ranges->tex` etc. directly instead of through the `r` the loop also uses:
  285 -> 265 (`entry_web_split`).
- `r = &font->ranges[idx];` at the retry label as
  `{ GlyphRange *e = font->ranges; r = (GlyphRange *) (idx * sizeof(GlyphRange) + (u32) e); }`: 265 -> 0.
  The single-set load of `&b->m[x]` is launched right before its `addu` (sched.c), so ours computed the shifts first
  and reorg stole the first `sll` into the preceding `bnez` slot; with the member in a user local the load comes first
  and the slot stays a `nop` (a load cannot go into a non-annulled slot). `r = e + idx` left the `addu` operands the
  other way round (5); the integer sum with the index first gives `addu $a2, $t0, $v1`. decomp-repair
  `symbol_row_base_local` (its member-row site, #4362).

Failed experiments that would otherwise be repeated:

- Spellings of the range address alone (`idx + font->ranges`, `font->ranges + idx`, `&idx[font->ranges]`, byte
  casts on `font->ranges`): all compile to the same instructions (265).
- `r = font->ranges; r += idx;` (10): the load lands in `r` and the add is tied to it.
- The base staged in another long-lived local (`g = (GlyphSpan *) font->ranges; r = (GlyphRange *) g + idx;`): 10,
  the load goes to `$s0`.
- `u8 wide` with plain tests and `s32 wide` tested as `(u8) wide` both give the target's `andi $v0, $s6, 0xff`.

What is controlled evidence and what is one function:

One function. The sched.c reason for the base local matches `symbol_row_base_local`'s earlier case (a symbol base);
the operand-order effect of the integer sum is observed here only.
