---
title: texture rectangle builder ceil div and s16 clamps
kind: function
compiler: KMC GCC 2.7.2 -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: observation
date: 2026-12-07
---

What the function (or case) looked like and the exact compiler and flags:

A 740-instruction N64 sprite display-list builder, KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2 -g`. It frees and
reallocates the object's display list (`(chunks * 10 + 12) * 8` bytes), then writes a pipe sync, a `gSPDisplayList`,
`gSPTexture`, a combine mode, a render mode, `gDPSetPrimColor` from clamped colour channels, a texture image and two
set-tiles (4-bit and 8-bit arms), and then, per chunk of at most 0x800 bytes of texture memory, load sync, load tile,
pipe sync, set tile size and a `gSPScisTextureRectangle` (the `E4`, `E1`, `F1` words with the `MAX((s16)x, 0)` clamps and
the `(s16)xl * (s16)dsdx >> 7` corrections), the last chunk written out after the loop, then `gSPEndDisplayList`. The
saved best was the m2c draft at 36846: about 100 temporaries, a `void` allocator whose result was read through an
`unset_v0`, and the cursor split into two pointers.

The source change, and the measured result before and after (scores, the judge used):

Every score is `fast_judge.py` (the app's judge-worker, isolated). The app itself was down for the whole run, so none of
these could be submitted.

- Rewritten from the target's assembly with the SDK's macros on one `Gfx *gfx` (`Gfx *_g = gfx++` per command,
  `gSPScisTextureRectangle(gfx++, ...)` expanding `pkt` three times): 14599.
- The flags at 0x158 read as a halfword after a word at 0x154 (the draft's struct had the alternate index there), and the
  positions `s32` rather than `s16` (the target never sign-extends `x4`/`y4`; only the macro's casts do): 10582.
- `dsdx`/`dtdy` as `s32` (an `s16` spills with `sh`/`lhu`; the target's spills are words): 9973; the allocation size in a
  local computed before the `if (obj->dl)` free: 9682 (both together 9173).
- The texel width multiplied in place (`width = width * 4`, the target's `sll $t1, $t1, 2`), the row count likewise
  (`nrows = rows; rows = rows * 4;`, the target's `move $fp, $s4; sll $s4, $s4, 2`) and the last chunk's height written
  into the same `rows`: 7404 -> 7043 -> 4495.
- The 4-bit flag a plain `u8` local, not `volatile`: the target's `sb`/`lbu` at 0x1F is reload spilling a QImode pseudo
  into an 8-byte slot (big-endian, the byte at +7), not a volatile local: 7043 -> 5765.
- `chunks = h / rows + (h % rows != 0);` as `chunks = h / rows; if (h % rows != 0) { chunks++; }`. jump.c turns the
  guarded increment into the same `sltu; addu`, but the two extra references raise the count's global.c priority above
  the row-size variable's, so the count takes `$s7` and the row size the spill slot, as in the target: 4495 -> 1185.
- `rows = h;` moved from above `if (h * line <= 0x800) { chunks = 1; } else { rows = 0x800 / line; ... }` into the first
  arm: the branch keeps the source order (`beqz` to the division arm, the copy in its delay slot) instead of jump.c
  inverting it: 1185 -> 620.
- The line size computed into the width variable (`width = (width + 7) & 0x1F8;`, the target's `andi $t1, $v0, 0x1f8`):
  620 -> 415.
- The colour channels `s16` (and alpha `u8`): `r = obj->red * 2; if (r > 0xFF) r = 0xFF;` then compiles to the target's
  `sll $v1, $v0, 1; sll $v0, $v0, 1; slti $v0, $v0, 0x100` (one shift for the local, one for the compare, after combine
  folds the truncation and the sign extension away), and the scaled arm `(red * alpha) >> 6` keeps its `move`. A
  20-line snippet with `compile_snippet.py` found the type in one run after a dozen spellings of the `int` clamp had all
  compiled alike: 415 -> 30 -> 25.

Left at 25: the target's frame is 8 bytes larger (0x90 against 0x88), one more 8-byte spill slot whose pseudo has no
instruction left; every instruction, register and the other spill offsets agree. The last spill (the 8-bit load tile's
`lrs << 14` word) is at 0x64 in the target and 0x5c here.

Failed experiments that would otherwise be repeated:

- Clamp spellings with `int`/`u32` channels (`if (e >= 0x100) r = 0xFF; else r = e;`, ternaries both ways, a temporary
  copied into the local, `<< 1` for `* 2`): one shift or a `move`, never the two shifts; `u8`/`u16` channels give the
  `move` in both arms (640).
- For the frame: six random declaration orders, `uls = 0` placed elsewhere or set in the loop body, `for`/`while`/
  `do`-`while` loop forms, `t = uls = 0`: none changes the frame (or all score worse).
- `prove_chain.py --families all` from 415 found one step (`member_width_local`, 410) and from 25 nothing in 1500 judged
  children.

What is controlled evidence and what is one function:

One function, judged by the app's judge-worker in isolation (not recorded: the app was not running). The `s16` clamp shape
was reproduced in a standalone snippet. decomp-repair families from this run: `ceil_div_increment`,
`overwritten_init_arm_sink`, `clamp_local_short`.
