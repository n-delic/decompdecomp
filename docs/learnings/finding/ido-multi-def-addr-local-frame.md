---
title: IDO 7.1 multi-def pointer-offset and literal local frame drop
kind: finding
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: observation
date: 2026-12-11
---

What the function (or case) looked like and the exact compiler and flags:

An N64 function (`func_80305000`, 179 instructions) compiled with `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`. The saved best matched every instruction except the stack frame size (`-0x70` vs target `-0x68`) and stack offsets (`sp28` at `0x30($sp)` vs target `0x28($sp)`, `arg0` caller slot at `0x70($sp)` vs `0x68($sp)`). It declared three locals: `void *sp24;` (reassigned 5 times to `arg0 + 0x448`, `arg0 + 0x5DC`, `arg0 + 0x770`, `arg0 + 0x904`, `arg0 + 0xA98`, each read in straight-line calls immediately after), `f32 k_22p7;` (assigned once to `22.7f`), and `f32 sp28[16];`.

The source change, and the measured result before and after (scores, the judge used):

Inlining both `k_22p7` (`22.7f`) and every straight-line assignment/use of `sp24` (`arg0 + 0x448`, etc.) simultaneously—leaving only `f32 sp28[16];` declared—dropped the frame from `0x70` to `0x68` and let IDO 7.1 CSE-spill `arg0 + off` to `0x24($sp)` below `sp28[16]`. Measured with `fast_judge.py` and confirmed with `compile_and_diff` (`setup.py try`): score `12 -> 0` (byte-identical).

Extended `frame_copy_local_fold` (`inline_const_and_addr_locals` in `decomp-repair` PR #2938) to also inline multi-definition straight-line address/literal locals alongside single-def locals in the sequential clean-local pass; verified `decomprepair run frame_copy_local_fold` on the saved best proposes a single candidate scoring `0`.

Failed experiments that would otherwise be repeated:

- Removing only `k_22p7` while keeping `sp24` left the 8-byte-aligned frame at `0x70` (score 12–13): `sp24` (4 bytes) + `sp28[16]` (64 bytes) = 68 bytes, still padded up to `0x48` bytes.
- Reordering declarations (`sp28` before `sp24`/`k_22p7`, `sp24` as `s32`, shrinking `sp28[12]`) scored 12–24 without shrinking the frame to `0x68`.

What is controlled evidence and what is one function:

One function (`func_80305000`) verified with `fast_judge.py` and the app's `compile_and_diff` judge (`12 -> 0`), consistent with IDO 7.1's observed top-down 4-byte-per-user-local frame reservation rounded to 8 bytes.
