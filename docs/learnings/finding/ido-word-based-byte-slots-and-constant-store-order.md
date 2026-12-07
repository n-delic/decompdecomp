---
title: ido word based byte slots and constant store order
kind: finding
compiler: IDO 7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: verified
date: 2026-12-07
---

What the function (or case) looked like and the exact compiler and flags:

Seven near-misses (12 to 20, register or stack rows only) in an N64 game built with IDO 7.1 (C++ through NCC, C
equivalents match), all under the project profile above; no profile change was needed for any of them.

The source change, and the measured result before and after (scores, the app's judge):

1. Byte call results at word-aligned slots (64 instructions, 12 -> 0). The target stores four `u8` call results with
   `sb $v0, 0x58/0x54/0x50/0x4c($sp)` (the byte at the base of its word). A scalar `u8` local sits at the word's last
   byte (`0x5f`), packed `u8` locals share one word. One-element arrays (`u8 a[1];`, used as `a[0]`) sit at the word
   base; the remaining one-word shift came from naming the returned pointer in a local (`void *p = call(...);
   *(f32 *)((char *)p + 0x7DC) = 0.0f;`): every declared local costs a slot even when it lives in a register.
   The one-element arrays are scaffolding in the skill's sense (a plausible origin is an out-parameter array), reported
   as such.
2. Frame gaps filled by register locals (88 instructions, 14 -> 0). The saved best held an `s32 sp48[2]` whose `[1]`
   was a separate value and a wrapper block of `__repair` locals. Declaring the locals in target slot order (first
   declared highest), with the two call results that live in `$s0`/`$v0` declared where the target's unused words are
   (0x5c, 0x50), the pair split into two scalars, and the uninitialised vector as `f32 pos[4]` (filling the free 8
   bytes above it) matched.
3. A temp-number shift from a re-read global (byte flag test, 15 -> 0). m2c's `(x & 0xFFFFu) & 0x8000` mask shifted
   the first temporaries by one; dropping it shifted the later ones the other way (50). Comparing the local just
   assigned from the global (`sp44 = *D; if (sp44 != 0xE)`) instead of re-reading `*D` matched.
4. A discarded virtual call result typed `void` (15 -> 0): frees `$v0` for the next vtable pointer
   (`discarded_indirect_result_void` already writes it).
5. A computed store and a constant store (20 -> 0): m2c's `t = (g() - 0.5f) * D; p->bc = 1.5f; p->b4 = t;` keeps
   the product and the constant in each other's float registers; `p->b4 = (g() - 0.5f) * D; p->bc = 1.5f;` matched.
   decomp-repair family `temp_store_past_constant_stores`.
6. Two twins storing `0x9C = 0x1E9` and `0xA6 = 1` (20 -> 0 each): the two stores on one line (IDO emits same-line
   stores reversed; `same_line_store_reverse` on current main finds it).

Failed experiments that would otherwise be repeated:

- A vector normaliser (frame 0x38): a plain rewrite gives frame 0x40 (24); all 24 declaration orders of x, y, z,
  len and all 128 `register` subsets: no change; ido-5.3 the same.
- A ring-buffer print loop: only `addu $t7` versus `$v0` for the row address; record array, `s32[][2]`, pointer
  local, `u32` index, variadic prototype, ido-5.3: all 15.
- A MIDI-style variable-length reader: plain C 20 (`$t0/$t1` for two loop temps where the target has `$t6/$t7`);
  a dozen loop spellings and ido-5.3 the same.
- `(s32)(f * 255.0f) & 0xFF` passed to a colour setter: the trunc result lands in `$a3`, the target's in `$v0`
  (20); u8 prototype, locals, casts, ido-5.3: no gain.
- A byte flag accessor (`return D & 0x10;`): the target loads into `$t6`/`$t8`, plain C into `$v0` (20); casts,
  switch, locals, return types, ido-5.3 (kept copy): no gain.

What is controlled evidence and what is one function:

Each item is one function judged by the app (verified); item 6 is two twins. Items 1 and 3 are single observations
of layout and temporary numbering, not a compiler-source explanation.
