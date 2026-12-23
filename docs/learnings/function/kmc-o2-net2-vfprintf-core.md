---
title: a vsprintf core is Net/2's vfprintf: the published body, a parameter copy after the pad arrays and an enum base
kind: function
compiler: KMC GCC 2.7.2 -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-23
---

What the function looked like: a 729-instruction `vsprintf` core in an N64 game, kept as a stub at 69183 after 16
attempts. Signs of the source: two 16-byte pads (spaces, zeros) copied to the frame with `lwl/lwr`, a jump table over
`' '`..`'x'`, the strings "(null)" and "bug in vfprintf: bad base", 0x27 (`MAXFRACT`), a 348-byte buffer
(308 + 39 + 1), and its neighbour, already matched, Net/2's `cvt`.

The source change, and the measured result (app judge, function's own profile):
- Net/2's `vfprintf` body with `memcpy(str, ..); str += ..` for the output macro, a binary (`%b`) base, automatic pad
  arrays with initialisers and `return strlen(start)`: 1750 at the first compile, frame and spill slots right.
- `memcpy` by its address name, and `__builtin_memcpy` where the size is a constant (16, 1, 2): 850.
- `fmt = fmt0;` with `fmt` declared first and set after the pad arrays (`sw $a1` comes after the last `swr`): 690.
  Decomp-repair rule `parameter_copy_after_frame_initialisers`.
- `enum { OCT, DEC, HEX, BIN } base;`: the inner switch compares equal four times, with no `slti` and sign test: 0.
  `u32 base` or `switch ((u32) base)` (decomp-repair `unsigned_switch`, plain-number labels only) is 0 too.

Failed experiments that would otherwise be repeated:
- the format parameter stepped itself, everything else exact: 160 (the copies take `$a1` as their source address);
- the copy declared with its initialiser after the arrays (`u8 *fmt = fmt_in;`): 45, spill slots follow declaration
  order.

What is controlled evidence and what is one function: the edits are controlled on one function. That the original's
`base` was an enum is what the published source has, not something the bytes can show.
