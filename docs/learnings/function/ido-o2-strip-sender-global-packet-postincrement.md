---
title: IDO -O2 packets through a global display-list cursor, the cursor stepped with ++ on its own type
kind: function
compiler: ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: verified
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags:

A 123-instruction N64 function that sends a triangle strip in batches of up to 16 vertices: one vertex command a batch, one
triangle command a step with a flag that turns the winding. The project profile for it was ido-7.1; it is exact under ido-5.3
at the same flags. The app's best was 1815 after 44 attempts. A hand search under 5.3 had reached 30 with three dead locals
and empty `if (d) {}` tests, every instruction right and the flag in `$a0` where the target has `$t0`.

The source change, and the measured result before and after (scores, the judge used):

Written from the SDK macros it was exact at the first compile (`fast_judge.py` 0, then applied in the app: matched). The
sister game's public decomp (n64decomp/pw64, MIT, `src/kernel/geometry.c`) has the same function, and its shape was the guide:

```c
{ Packet *g = cursor++; g->w0 = A; g->w1 = B; }      /* cursor: the extern Packet * global */
```

What decides the registers is the `++`. From the 30 source with its dead locals removed (1166), under ido-5.3:

| edit | score |
|---|---|
| dead locals and empty tests removed | 1166 |
| and the shared pointer set by `*cursor++` in place of `p = cursor; cursor = p + 2;` | 80 |
| and that pointer local to each packet's block | 20 |

On the machine draft with its batch count repaired, a block a packet with `cursor = pkt + 2` is 1171, the same with a record
type and `cursor = pkt + 1` 1171, and with `cursor++` 80. The instructions are the same each time; only registers move.

The machine draft goes to 0 by rules alone (decomp-repair #5098), under ido-5.3: 2040, `short_batch_count_reused` 1596,
`global_packet_typed_postincrement` 80, `repeated_byte_mask_dropped` 20, `counter_step_before_toggle_in_test` 0.

Failed experiments that would otherwise be repeated:

- The exact source under ido-7.1: 1605. The four rules' chain there: 2020, 2631, 1595, 1605, 1605.
- From the exact source: the flag as `s32` with `^= 1` 210 (`(flag ^ 1) & 0xFF` on an `s32` is 0, as is a `u8` with `^= 1`); the
  batch size as `n = 16; if (count < 16) { n = count; }` 260; one packet pointer shared by the function 60.
- From the exact source, these change nothing: `do`/`while` for either loop, the clamp as a ternary, the SDK's zero flag byte
  left out, the vertex index scaled into a local.

What is controlled evidence and what is one function:

One function. The edits above were judged one at a time on fixed sources, but no small test case was made. That uopt counts the
`++` as one value more, which moves the later registers by one, is a guess from the rows, not read from the compiler.
