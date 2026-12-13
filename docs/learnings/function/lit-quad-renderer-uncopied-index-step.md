---
title: A lit quad renderer: one loop copy that never steps its index pointer (293156 -> 0)
kind: function
compiler: SN64 GCC 2.7.2 (sn-n64-272-0001) -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: verified
date: 2026-12-13
---

What the function (or case) looked like and the exact compiler and flags:

A 5519-instruction quad renderer of an N64 game, frame 0x268, SN64 GCC 2.7.2 with the project's flags. It is the
already matched unlit renderer of the same file (a 4731-instruction sibling) with per-vertex lighting added in the
`< 2` branch: a light record `lt = &lights[mesh->id / 100]` (direction `s16` at 0x2A/0x2C/0x2E), a normal table
`nt` (four `s16` indices per quad at `ix = nt + nt[-2] * 4`), a byte "lit" flag cache and an `s16` colour cache. Each
of four sections repeats one loop: transform two vertices (the sibling's `XF` macro), then either light two vertices
(first pass) or emit the quad with lit colours (`LITEMIT`). The `>= 2` branch is the sibling's code unchanged.

The source change, and the measured result before and after (scores, the judge used):

Measured with the app's judge (`setup.py try`) and `fast_judge.py`, the steps in order:

- The saved m2c best: 293156. A rewrite from the sibling's macros plus the lighting: 124058.
- `u32 rgb` with `lg = (s32)(rgb & 0xFF00) >> 8` (sra) and `lb = (rgb >> 16) & 0xFF` (srl), `s16` colours, an unused
  16-byte vector local before the lighting vector (frame 0x268, the vector at sp+0x20), and `q`, `v`, `lt`, `nt`,
  `d` declared first (their spill slots 0x54..0x74 follow declaration order): 99925.
- The cache written through an integer address, `*(s16 *)((u32)&cache[0].x + i * 8)`, so loop.c hoists `cache+2` and
  `cache+4` as the target's `addiu s2, t7, 2` invariants, and a function-level `u8 *flags = flag_cache` for the clear loop:
  57024. (Direct `cache[i].y` gave `lui $at; addu; sh %lo(sym)($at)`; per-field pointer locals hoisted them in the wrong
  order.)
- Colour packing spelled `{ s32 c = r << 8; p[6] = g + c; }` keeps the `sll 16; sra 8` pair (36249; the
  `shifted_term_multiply` family's `r * 256` reaches the same).
- `ix = ...` before `q = ...` in each section (33035); shading in vertex order 0, 1, 3, 2 with the colour read from
  `c3` shaded by `ix[3]` (29685); a block-local `Quad *p = q` at the top of the visible block used for the u/v loads
  after the colour branches, so they come off a reloaded `q` in `$a1` instead of the `q + 3` giv (24160).
- **The `unk24 != 0` emit loop never advances `ix`** (the target's loop tail steps `d`, `v` and `q` only): dropping
  that `ix += 4` took 24160 -> 3002. With the step, loop.c made `ix` a biv and reduced `ix + 6` to a giv in a saved
  register; the target's loop has no giv and keeps the matrix base (a symbol address) in `$s1` instead. No spelling of the
  loop got there while the step was in (an explicit matrix pointer in that loop fixed it locally and broke the other
  loops' allocation).
- `p` set in each colour branch (`p = q; r0 = p->c0[0];`), so `$a1` is loaded there as in the target (1542);
  increment order `d += 2; v++; ix += 4; q++;` in the stepping copies (840), the normal pointer as
  `(SV *)((i) * 8 + (u32)nt)` for `addu v1, v1, t8` (790), and the `unk14` store of the unlit branch only in the first
  section's copy (a flag argument to the macro): 0, accepted by the app (5519 instructions, byte-identical).

Failed experiments that would otherwise be repeated:

- Separate block-local `ix` per section, or per branch, with the step still in: same or worse (the giv still wins).
- `register` on `ix`: no change. `lt` set after the two matrix calls: worse (77056 from 57024).
- Duplicating the post-branch emit tail into both colour branches (hoping cross-jumping merges it back): 506059.

What is controlled evidence and what is one function:

One function. The missing step is the original game's bug, read from the target's loop tail (count the pointer
increments before the back branch of each copy of a repeated loop). The `copied_loop_step_drop` family of
decomp-repair proposes it: it drops a trailing step that another copy of the loop also ends with, one child per loop.
