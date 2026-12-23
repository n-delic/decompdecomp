---
title: a texture-setup function (1822 instructions) exact at the first compile from one tile-load and one block-load macro expanded in every format arm (KMC GCC 2.7.2 -O2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-23
---

What the function looked like: an N64 function that takes a pointer to the display-list cursor, a texture record, a palette table and
two optional rectangles. An `if` chain on the format byte, then on the texel size, has nine arms, and each arm loads either the rectangle
(seven packets, a tile load) or the whole texture (seven packets, a block load). The cursor is a local whose address goes to a
call at the end, so each `gfx++` is a `sw` to its slot (`addiu $v0, $a1, 0x8; sw $v0, 0x10($sp)`, seven times in a row). m2c's draft
stood at 99985: raw word stores, and five shared tails reached by `goto` with the opcode words in carrier locals.

**By hand.** One typed rewrite, 0 at the first compile (isolated judge and app). Every packet is
`{ Gfx *cmd = gfx++; cmd->w0 = A; cmd->w1 = B; }`; the two loads are one macro each, expanded whole in every arm. No intermediate was
scored, so which part pays off alone is not known.

- **The shared tails are not in the source.** jump2 cross-jumps the identical ends of the arms (`j` into the middle of another arm's
  last packets, the differing constant left in `$v0`). Don't write a shared tail or carriers: write each arm in full.
- **The width in 64-bit words tells the texel size**, from `MAX(1, w * bytes / 8)` on a `u16` width: `w * 2 / 8` is a signed `/ 4`
  (`bgez; addiu 3; sra 2`), `w * 4 / 8` is `srl 1; blez`, and `w / 8` and `w / 16` are done unsigned (`srl; beqz`).
- `addiu $v1, $zero, 0x800; blez ..; addiu $v1, $a1, 0x7FF` before a `div` is `(0x800 + MAX(1, n) - 1) / MAX(1, n)` with the constant
  folded into both arms of the conditional: write `MAX` as `(1 > n ? 1 : n)`, no staged locals.
- `slti 0x800; beql; addiu 0x7FF` is `x < 0x7FF ? x : 0x7FF`.
- Stores to `-0x8` and `-0x4` off the cursor with the cursor stored back unchanged are `gfx--;` and then an ordinary packet: the last
  tile size written again.

Size was no obstacle: 1822 instructions are 18 expansions of two macros. Count the distinct packet runs before judging a large
display-list function by its length.

The library offered no child from the draft (`gbi_texture_load` and its `_chain` and `_wide` forms, `gbi_macro_commands`, `gbi_macro_param_cursor`,
`gbi_param_shapes`, `gbi_post_increment`, `m2c_gbi_chain_cmd`): the texture-load family reads a returned cursor, not an address-taken
local, and nothing copies the cross-jumped tails back into the arms. That is a request on the repair list.

The match relies on no scaffolding and changed no profile. One function's evidence; the division forms are the compiler's and should hold
for any `u16` width.
