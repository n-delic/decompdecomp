---
title: a slot search the draft pass left as a guarded for (;;) with a byte offset is a counted for indexed by a shift (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function looked like: a 75-instruction N64 display-entry allocator. It searches a 32-byte-record `char` table
for the first slot marked 2 (`lb; beq $v0, $a1` with `slti $v0, $s0, 0xB4` in the delay slot, the offset stepped by
`addiu $v1, $v1, 0x20` after the counter's `slt`), returns -1 past 0xB4 slots, bumps the slot count and a high-water
mark, calls a setter with eight arguments and fills the entry's fields. The target's frame is 0x38 and the count sits
in `$a0` for the whole loop. The saved best was the machine draft after the draft pass: `g = (n > 0); j = 0; if (g) {
for (;;) { f = i < 0xB4; if (*(T + j) != 2) { i += 1; j += 0x20; if (i < n) continue; else goto blk; } break; } r = -1;
} else { blk: f = i < 0xB4; r = -1; } if (f == 0) return r;`, judged 532 (frame 0x30, every argument register round).

The source change and measurements (the app's judge worker, then `compile_and_diff`): the loop written as the counted
search it was, `for (i = 0; i < n; i++) { if (*(T + (i << 5)) == 2) break; } if (i >= 0xB4) return -1;`, the rest of
the draft unchanged: 0, byte-identical in the app. A clean rewrite from the assembly with the same loop (`while` or
`for`) was exact at the first compile too.

Failed experiments that would otherwise be repeated: the `for` with m2c's byte offset kept (`for (i = 0, o = 0; i < n;
i++, o += 0x20)`): 60. The stride written as a product, `*(T + i * 0x20)`: 465 (the shift is not the same RTL here, and
decomp-repair `const_mul_shift_factor` does not take this spelling). m2c's goto loop indexed by the counter: 1772.
The pinned library's `prove_chain --families all` from the draft stalls at 413 (`expression_or_near_repair`,
`entry_parameter_copy`, `constant_local`); `offset_search_loop_index_for` matched only the typed-cast `== 0` forms.

What is controlled evidence and what is one function: one function. decomp-repair #4190 extends
`offset_search_loop_index_for` with this form (one site per power-of-two stride, the shift written), and its one child
from the saved best judged 0.
