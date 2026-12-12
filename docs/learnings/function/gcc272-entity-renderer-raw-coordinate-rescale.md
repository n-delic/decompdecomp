---
title: Raw constants re-scaled by the same mask block keep a register copy (GCC 2.7.2)
kind: function
compiler: SN64 GCC 2.7.2 (sn-n64-272-0001) -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: verified
date: 2026-12-12
---

What the function looked like: an 891-instruction N64 entity renderer. It builds two four-vertex boxes from chained
constant stores, walks an entity table drawing a textured quad per entry (each texture coordinate converted with
`x = (x & 0x3F) * 16;`, the CLUT falling back to `tpage + id * 16` when the entry has none), then draws a shadow pass
with fixed coordinates. Most locals live in 8-byte reload spill slots (`sh` at +6, `sw` at +4).

The source changes and measurements (app judge, `setup.py try`), from a saved best of 325:
- The table entry pointer set before `i = 0;` instead of inside the loop's first test: 265 (`statement_slide`).
- `n = 32;` sunk from above `if (table != NULL) {` to its first statement (the target's `li` follows the `beqz`): 205
  (decomp-repair `guard_entry_init_sink`).
- `clut = tex->clut; id = tex->id; if (clut == 0) clut = tpage + id * 16;` as
  `id = tex->id; if (tex->clut != 0) { clut = tex->clut; } else { clut = tpage + id * 16; }`: 125; the `== 0` arm
  first scores 335 (`zero_default_load_arms`).
- The zero box chains (`q[i].vz = 0`, `w[i].vy = 0`) written before the -100/100/-80/80 chains, with `last = -1;
  count = 0;` left after them, before `range`: 125 -> 5 (`zero_store_runs_first`). Moving `count = 0;` up with the
  zero chains scores 25; moving `count` after `range` instead (65, found by `statement_slide`) is a dead end: from
  there every single move is worse or equal, and the library's whole set stopped at 65.
- The shadow pass's coordinates: `v1 = 0; v0 = v1; u0 = 0x100; ...` made cse fold `v0` to `sh $zero` where the target
  stores `v1`'s register (`sh $s3, 0x1de($sp)`). Writing the raw texel values (`u0 = 0x10; u1 = 0x2E; v2 = 0x1E`)
  followed by the same eight `(x & 0x3F) * 16` statements as the textured pass matched exactly
  (`mask_block_replay`); re-scaling only `v0` and `v1` is enough, `v1` alone stays 5.

Failed experiments that would otherwise be repeated: for the `sh $s3` row, `v0 = v1 = 0`, `v1` as s32/u32/s16/u8,
`v1 = n - 32`, every position of `v1 = 0` and `v0 = v1` across the setup (all fold to `$zero`); `volatile` count and
last (3666), a volatile read of the table pointer kept as inherited scaffolding is required (removing it: 675);
`do { } while (0)` fences around the counter stores (185 at best); every single-statement position of `last` and
`count` over the individual box stores (125).

Controlled evidence: one function. The chain 325 -> 265 -> 205 -> 125 -> 5 -> 0 is reproduced by the library families named above, each child
produced by `decomprepair propose --only <family>` and judged.
