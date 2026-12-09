---
title: Pool floats of an unrelocated overlay are literals, not absolute reads
kind: finding
compiler: sn-n64-281 -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64
evidence: verified
date: 2026-12-09
---

What the function (or case) looked like and the exact compiler and flags:
A 957-instruction N64 state function in an overlay linked without its KSEG0 bit (code at 0x8026xxxx, its jump table
and literal pool at 0x0020E360..0x0020E48C). The disassembly shows the pool loads as raw numbers
(`lui $at, 0x21` / `lwc1 $f0, -0x1C2C($at)`), a 29-entry jump table for a `switch` on a state field, and float
constants including compiler-made 2^31 (float to unsigned conversion) and a 2^32 double (unsigned to float).
Flags as above (the function's own; no profile change).

The source change, and the measured result before and after (scores, the judge used):
App judge (`setup.py try`). Saved best 50307 -> 12610 (switch rebuilt from the jump table, arms in code order) ->
5437 -> 1835 (absolute `*(f32 *)0x20E3D4` reads, with locals for reused constants; `if (arg0 == 0) .. else if
(arg0 == 1)` written as `switch (arg0)`; `v.x = v.z = 0.0f`). The last 1835 were register choices (2^32 vs 0.0 in
$f22/$f23; a missing `move $v1,$v0` for a camera pointer) that only literal source fixes: written with float
literals (`0.05f`, `(u32)` casts instead of hand-written 2^31 conversions), the compiler shares, hoists and keeps the
pool values in saved registers exactly as the game did -> 0 (byte-identical, 957 instructions). The camera copy
came from reading its fields through the global (`((Cam *)D_8005EA2C)->r[i]`) after the block copy, and the
color conversion from storing through a block-scoped `u32` temp.

Failed experiments that would otherwise be repeated:
- `extern const f32` symbols for the pool words: over-hoisting and `lui $v0,%hi()` forms, worse.
- Locals for every reused absolute constant: fixes some arms, never the loop preheader's register pair.
- Rewriting the camera copy as `cam->pos`, a `Vec3 *` temp, or declaration order: no change.

What is controlled evidence and what is one function:
One function. The local fast judge and the room host still report `.rdata+N ... has no address` for the literal
source (the candidate's own pool is not mapped onto the target's raw addresses), although the app's linked-byte
verdict is a match; scores from those tools are not comparable for literal source in such overlays.
decomp-repair PR #2822 lets `float_literal_global` recognise these raw pairs.
