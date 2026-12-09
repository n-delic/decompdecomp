---
title: A mesh drawer's texture loads, rewritten as GBI macros, matched by a cursor copy taken before the branch
kind: function
compiler: SN GCC 2.8.1 (sn-n64-281)
evidence: verified
date: 2026-12-09
---

What the function (or case) looked like and the exact compiler and flags:
A 564-instruction N64 mesh drawer (`Vtx *f(Gfx *gfx, Vtx *vtx, Mesh *mesh, s16 group)`), SN GCC 2.8.1
`-G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64`, plus the per-function `-mno-check-zero-division` (its three
`div`s have no `break 7`). For each face group it loads the group's texture through a local display-list cursor: when the
previous texture has the same size word only the image (`SetTextureImage`, `LoadSync`, `LoadBlock`), else the whole
`SetTile`/`SetTile`/`SetTileSize`/image/`LoadBlock` run, with a 16-colour TLUT load for the 4-bit type; then it fills
`Vtx` records from position, UV and colour tables and writes a triangle fan with `gSP2Triangles`/`gSP1Triangle`, flushing
a `gSPVertex` every 32 vertices, and ends with `gSPPopMatrix` and `gSPEndDisplayList`. The m2c draft did not compile and
the saved best (m2c-shaped, one `temp_s0_N` per command) was 26280 after four agents.

The source change, and the measured result before and after (scores, the judge used):
fast_judge (the app's judge-worker) with `-mno-check-zero-division`:
- A rewrite from the assembly, one edit list: commands as `CMD(g++, w0, w1)` on a local `Gfx *g = gfx;` set at the top of
  the loop body; the face part as a `static inline` helper taking `Gfx **`/`Vtx **` (the target's `addiu $t7,$sp,0x48`,
  the `&vtx` spill and `*pvtx = v; *pgfx = g;` at its end come from it); the scroll offsets read into locals before the
  face loop; `LoadBlock`'s count as `MIN(n, 0x7FF)` and its dxt as `(0x800 + MAX(1, x) - 1) / MAX(1, x)` with no `& 0xFFF`
  on the quotient: 4665.
- The texture word's flag as a `u32` read (`lw; and 0x800000`, not a byte), the tile masks as `word >> 8` (cms) and the
  byte at +7 (cmt), the SetTile line through `_SHIFTL(line, 9, 9)` (the mask turns `sra` into `srl`), `gSPVertex` and
  the triangle words in the macros' operand order: 695.
- The full gDPSetTile macro (every field through `_SHIFTL`) instead of a hand-folded word: 675.
- `Gfx *p = g;` next to the cursor's declaration, `g++;` before the inner texture-type test of the same-size arm, and
  that arm's two first commands written through `p`: **0**, then recorded as matched by the app (`suggest` with the
  compiler, the flags plus `-mno-check-zero-division`, and the source). Without the option the same source is 2700.
  decomp-repair `cursor_head_alias_arms` (PR 2849) proposes this last step; `prove_chain --families all` from 675 reached
  only 560 before it.

Failed experiments that would otherwise be repeated:
- The texture run as a `static inline Gfx *loadTex(Gfx *g, ...)`: 3575.
- `Gfx *p = g++;` as the first statement of the same-size arm: 340. The copy at the head of the loop body or right before
  the outer `if` both give 0; stepping after the first command in each arm (`CMD(p, A); g++;`) gives 1425.

What is controlled evidence and what is one function:
One function. The delay-slot reading (the target fills `beqz prev` with `addu $a1,$s0,$zero`, so the copy has to be made
before that branch, and the shared step fills the type test's slot) is from this function's assembly and reorg.c's
fill-from-before-the-branch rule, not a controlled test. Scaffolding: the copy `p` is a faithful but unusual spelling; the
rest is ordinary GBI macro code.
