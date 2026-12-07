---
title: IDO 7.1 NCC keeps a float multiply's source order where cfe puts the indirect load first; frame gaps from m2c locals
kind: finding
compiler: ido-7.1-ncc -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: verified
date: 2026-12-07
---

What the function (or case) looked like and the exact compiler and flags:

Three near-misses of an N64 flight game written in C++ and built with IDO 7.1 (until now matched as C under
`ido-7.1`, the flags above):

- a 27-instruction float function: a call with three out-parameters, then `v = 200 - 200 * *p + 3.5` when it
  returned non-zero. Score 5: the only row was `mul.s $f8, $f0, $f6` (constant first) against `mul.s $f8, $f6, $f0`;
- a 157-instruction setup routine (score 2: frame 0x48 against 0x28);
- a 37-instruction matrix setter (score 7: frame 0x28 against 0x20 and an `addu` operand order).

The source change, and the measured result before and after (scores, the judge used):

- The multiply: the plain C, compiled with the same install's C++ driver (`NCC`, toolchain `ido-7.1-ncc`, same
  flags), is byte-identical (5 -> 0, standalone app judge). cfe always takes the indirect load first in a commutative
  float multiply against a literal (`ido-float-mul-global-factor-order.md`); edgcpfe keeps the written order. The N64
  console now lists `ido-7.1-ncc` (not automatic), so a `compiler_experiments` trial can test it and `suggest` with its
  trial id applies it per function.
- The setup routine, 2 -> 0 (app judge): only the first-declared global copy kept as a local; m2c's float-literal
  locals, call-result copies and the two matrix-pointer locals (`arg0 + 0xC70`, `arg0 + 0xB8C`) written inline at
  each use (IDO spills the common subexpression to the slot the target has).
- The matrix setter, 7 -> 0 (app judge): a `volatile` scratch, the argument copy and both pointer locals removed
  (frame), then the strided reads `arg0 + arg0[0x228] * 0x14 + 0x1D4` written as a record array
  `((Rec *)(arg0 + 0x1D4))[arg0[0x228]].x`, which gave `addu $v0, $a3, $t7` (base first).

Failed experiments that would otherwise be repeated:

For the multiply under cfe (all 5 or worse): both factor orders, parentheses, casts, `sp40[0]`, an `s32` holding
the address, a pointer copy, `range`/`const`/`static const` locals for 200, a float local for the load (its own
register: 25-32), the line splits of `ido-same-line-store-order.md`, `(&k)[0]` (stack store, 600+), ido-5.3 and
-O3. `var = 200; var -= 200 * *p; var += 3.5` and the same through a reused parameter do flip the multiply but put
the difference in the variable's register (15). For the matrix setter `idx * 0x14 + arg0` and `(s32)` sums stayed 10.

What is controlled evidence and what is one function:

The NCC/cfe difference is controlled: one source, two drivers of one install (tests/test_n64_ido71_ncc.py). The
two frame fixes are one function each.
