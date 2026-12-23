---
title: A guarded do/while has a smaller frame than the for loop it came from (KMC GCC 2.7.2 -g)
kind: finding
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: verified
date: 2026-12-23
---

A 315-instruction N64 rigid-body step with two damping loops over an unsigned frame count, and float arrays on the
stack passed to matrix routines.

m2c writes each loop `i = 0; if (n != 0) { do { a[0] *= k0; a[1] *= k1; i += 1; a[2] *= k2; } while (i < (u32) n); }`.
Writing both as `for (i = 0; i < (u32) n; i++) { ... }` changes no instruction but the frame: it grows by 16 bytes, to
the target's 0xA8, and every stack offset row goes away (exact judge: 14 -> 0 on the hand-repaired draft, with the
function's profile carrying `-g`). So when only the frame is 16 bytes short and the code has guarded do-whiles, try the
`for` before inventing a larger array or an unused local.

Failed experiment: padding one of the stack arrays also reaches 0, but it is invented source.

Also needed there: `-g` added to the profile (without it nine `nop`s are missing), and `M2C_BITWISE(f32, word)` read
as `*(f32 *)&word` (decomp-repair `m2c_bitwise_float_member_reinterpret`, `m2c_repeated_flag_test_inline`,
`guarded_nonzero_unsigned_do_while_for`).
