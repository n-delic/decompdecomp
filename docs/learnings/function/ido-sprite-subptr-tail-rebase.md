---
title: Sprite init tail stores rebased onto offset sub-pointer under IDO 5.3
kind: function
compiler: ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:

- `func_802341E0` (`initSpriteFromDataset`, 177 instructions, N64 Aero Fighters Assault).
- Default project profile scored 515 on the saved best; under `ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul` the saved best scored 195 (7 register, 4 operand, 4 reordered).
- After `d = (s16 *)(arg0 + 0x18);` (an embedded `Sprite` sub-struct at offset `0x18`), the saved best wrote `d[8]`, `d[9]`, `d[11]`, `d[14]`, `d[15]` through `d`, but mistakenly wrote the interleaved/trailing stores (`0x18..0x1B`, `0x20`, `0x40`, `0x42`, `0x8`, `0xC`) through `arg0` instead of `d` — with `0x1A` and `0x19` swapped — and also passed stray `arg0` arguments to `uvMemAlloc` and `debugPrintf`.

The source change, and the measured result before and after (scores, the judge used):

- Rebased all post-`d` trailing stores from `arg0 + off` / `arg0[off]` onto `(u8 *)d + off` / `((u8 *)d)[off]` (preserving the target offsets, which are relative to `$v0 = arg0 + 0x18`) and ordered the four `0xFF` byte stores `0x18, 0x19, 0x1A, 0x1B`.
- Dropped the stray trailing `arg0` arguments from `uvMemAlloc` and `debugPrintf`.
- Measured with `fast_judge.py --toolchain ido-5.3 --replace-flags='-O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul'` and confirmed via `suggest`:
  - Saved best (project default profile): `515`
  - Saved best (`ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul`): `195`
  - Rebased tail stores (`subptr_tail_store_rebase` child): `0` (byte-identical)
  - Rebased tail stores + stray `arg0` args dropped: `0` (byte-identical, submitted and matched via `suggest`)
- Scaffolding retained: the `do { do { debugPrintf(sSpriteUnsupportedFormatMsg, var_v1[1]); } while (0); } while (0);` wrapper in the `default:` arm.
- Automated in `RetroReversing/decomp-repair` as Rust-only family `subptr_tail_store_rebase` (PR #3800).

Failed experiments that would otherwise be repeated:

- Removing the `do { do { ... } while (0); } while (0);` wrapper around the `default:` `debugPrintf` call swapped `$v0`/`$v1` across the switch and tail (0 -> 125).

What is controlled evidence and what is one function:

- Controlled on `func_802341E0`: rebasing the post-`d` tail stores from `arg0` onto `d` (with ascending `0x18..0x1B` byte-store order) is a single-step `195 -> 0` transition under `ido-5.3`, reproduced automatically by `subptr_tail_store_rebase`.
- One-function evidence; the broader applicability of `subptr_tail_store_rebase` rests on the common pattern of misattributing sub-struct tail offsets to the parent pointer in saved drafts.
