---
title: Table sine/cosine leaves that reuse `$t6` and `$f4` in place are hand-written assembly
kind: finding
compiler: ido-7.1 and ido-5.3, -O1/-O2/-O3 -mips1
evidence: observation
date: 2026-12-21
---

Five N64 leaves of 20 and 27 instructions multiply an angle by a constant, convert it, mask it with 0x7FF and load from a
table. `$t6` goes through `mfc1`, `andi`, `sll` and `addu` in place, and `$f4` through `mul.s`. An assembler reproducing the
bytes says little by itself. What decides it:

- `$t6`-`$t9` and `$f4`-`$f10` are IDO's expression temporaries. In the 505 matched IDO functions of that game the only
  in-place `andi` on `$t6`-`$t9` and float operations on `$f4`-`$f10` are parts of the compiler's own unsigned
  int/float conversions (the `cfc1` test after `cvt.w.s`, the 2^32 add). `sll $tN, $tN` proves nothing: constant
  multiplies make it (103 cases).
- C can update a register in place with `register` locals (`v *= k; i &= 0x7FF; i <<= 2;`), but the locals then get
  `$f18`, `$t0` and `$t1`, never a temporary, and the conversion's saved `$31` takes `$t6` where the target has `$t7`.
- The 27-instruction one takes a float in `$a0`, stores all four argument registers and then uses `$a1`/`$a2`
  directly. A struct argument with an unused fourth parameter stores only `$a0` and `$a3`.
- Neighbouring code cannot be C: one routine ands four `cfc1 $31` condition reads together.

Failed: 36 C forms (struct, union, bit-cast and variadic arguments, index and pointer locals, `register` locals) in 432
compiles; the best is 390.
