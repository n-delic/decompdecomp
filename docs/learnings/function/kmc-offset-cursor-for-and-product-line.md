---
title: A guarded offset cursor is an indexed for, and -g keeps a distance's operands on one line (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: observation
date: 2026-12-22
---

A 62-instruction N64 nearest-point search, compiled with `gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g` (the
function's profile had no `-g`; its matched neighbours did).

The source change, measured with the standalone judge from the saved m2c best (430; 470 with `-g` alone):

- m2c's `if (count != 0) { off = 0; do { ref = base + off; ..; i += 1; off += 0x1C; } while (i < count); }` as
  `for (i = 0; i < count; i++) { ref = base + i * 0x1C; .. }`: 470 -> 216. The loop keeps the global pointer loaded
  for the entry test in one register through the body.
- `dx = ..; dy = ..; dist = dx * dx + dy * dy;` on one source line: 216 -> 16 (no `nop` before either `mul.s`).
- The callee's out-parameter as one word, not m2c's `M2C_UNK sp20[4]`: 16 -> 0 (frame 0x58 -> 0x50).

A clean typed rewrite with the same three points was exact at once. These are decomp-repair's rules
`guarded_offset_cursor_index_for`, `debug_product_operands_line_join` and `address_only_unknown_array_to_scalar`.

One function: the steps are measured, the explanation of the `nop`s follows `debug_statement_run_line_join`.
