---
title: IDO -g3 -O1, a Gbi macro's temporary is block-local, %hi(G+K) needs a record member, and ido-5.3 copies records through $at
kind: finding
compiler: ido-5.3 -g3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

Three functions of one N64 racing game, all matched in one session after moving each to `-g3 -O1 -mips1` (a `nop` after
loads = MIPS I; `-g3` keeps ugen's order):

1. A 275-instruction texture-rectangle display-list builder, ido-5.3 `-g3 -O1 -mips1`, with `register` locals, two Gbi
   macros (`gSPTexture`, `gDPLoadSync`) and u64 command copies.
2. A 397-instruction race loop, ido-7.1 `-g3 -O1 -mips1`, reading globals at `%hi(G+K)`.
3. A 375-instruction boot routine (message queues, VI mode, controller-pak handles), ido-5.3 `-g3 -O1 -mips1`.

The source change, and the measured result before and after (scores, the judge used):

1. Function-scope temporaries `Gfx *g2C, *g28;` with `g = gfx++; g->w0 = ..; g->w1 = ..;`: 740. Written as the macro's own
   block `{ Gfx *_g = gfx++; _g->w0 = ..; _g->w1 = ..; }`, both, declarations dropped: 0. Only the first: 864 (slots swap).
   The block makes ugen emit what it was holding back: a `register` local's `move $s0, $zero` (otherwise emitted ten
   instructions later, just before the next branch) and the previous statement's post-increments (`(gfx++)->dw =
   (src++)->dw + s2;`), which without the block merge with the macro's `gfx++`. The copies themselves: one statement with
   both post-increments loads src then gfx and stores gfx then src, as the target; `gfx++; src++;` in either order does not.
   `register` locals declared after the frame locals (their order shapes the frame): 1313 -> 1075. Repair request 1797945706-9ac7.
2. A global read at `lui %hi(G+2); sh %lo(G+2)` needs `extern struct { s16 a; s16 b; } G; G.b`: 0. The cast m2c writes,
   `*(s16 *)((s8 *)&G + 2)`, and `((struct { s8 p[2]; s16 v; } *)&G)->v` both give `addiu %lo(G); sh 2($t)` (1885); so does
   a constant subscript `G[1]`. An address passed at `%hi(G+0x1C)` took a symbol of its own (`extern u8 D_<addr>[];`):
   `&G + 7`, `&G.member`, `&G[3][4]` all gave `addiu %lo(G); addiu 0x1c` (400 -> 0). Repair request 1797944438-a44e
   (decomp-repair's `field_struct_view` children use `__typeof__`, which IDO's front end rejects).
3. A 0x68-byte record assignment (`gPfsSlotHandles[i] = gPfsInitHandles[i]` with a word-aligned record): ido-7.1 `-g3`
   gives 80, its copy loop's words in `$t` registers; ido-5.3 `-g3` copies through `$at` (`lw $at, 0($t8); sw $at, 0($t0)`),
   as the target: 0. A word copy loop through `$at` tells ido-5.3 from 7.1. An unaligned `u8 pad[0x68]` record copies
   with `lwl/lwr`.

Failed experiments that would otherwise be repeated:

- (1) `gfx++, src++;`, `src++, gfx++;`, `++src, ++gfx;`, `g28 = (++src, ++gfx); gfx++;`: 740-1332, never the target's
  order; only the block fixes it. Moving `s0 = 0;` (initialiser, top, before the last `if`, after the macro): 740-885.
- (2) `obj->member` views of the address through casts, and array subscripts, never fold the offset into the relocation.

What is controlled evidence and what is one function:

- Each is one function, judged by the app's own judge (fast_judge) and confirmed by an exact `compiler_experiments` trial
  applied with `suggest`. The reasons (ugen flushing at a block, the front end folding only member offsets) are hypotheses
  from the measured spellings, not read from IDO's source (there is none).
