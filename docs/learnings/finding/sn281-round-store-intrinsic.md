---
title: sn281 round store intrinsic
kind: finding
compiler: SN64 GCC 2.8.1 (sn-n64-281) -O2 -G0 -mips3 -mno-check-zero-division
evidence: controlled
date: 2026-12-11
---

What the function (or case) looked like and the exact compiler and flags:

A 662-instruction N64 mesh display-list builder (SN GCC 2.8.1, `-O2 -G0 -mips3 -mgas -meb -mcpu=VR4300 -mhard-float
-mfp64` plus `-mno-check-zero-division`) writes three transformed vertex coordinates as
`lwc1 $f0,..; round.w.s $f0,$f0; mfc1 $s4,$f0; sh $s4,off($a0)` three times, then `sh $zero` for the fourth field.
`$s4` is reload's spill register in the whole function: the integer goes straight from the FPU into the register the
store uses, and the float is rounded in its own register.

The source change, and the measured result before and after (scores, the judge used):

With the cast intrinsic, `v->x = __builtin_sn_round_w_s(p->x);`, cc1n64 rounds into another FPU register
(`round.w.s $f0,$f1`) and the integer becomes a pseudo the allocator places (`mfc1 $s5`), shifting the whole
function's allocation: 2761 with the rest of the source unchanged. The store form
`__builtin_sn_round_w_s_to(v->x, p->x);` (driver define: an asm with the destination lvalue as its `"=r"` output and the
float tied to an `"=f"` scratch, `round.w.s %1,%1; mfc1 %0,%1`) reproduces the block exactly: a `"=r"` output whose
operand is memory is reloaded through the spill register and stored, and the tied operand rounds in place. With the
rest of the source then reworked the function went from 7460 to 230 (fast judge with the extra flag); every round
block matched. An untied form (`"=f"(t) : "f"(x)`) gave `round.w.s $f0,$f1` again (2636).

Failed experiments that would otherwise be repeated:

`({ int r; __asm__("round.w.s %0,%1" : "=f"(r) : "f"(x)); r; })` does not compile: "impossible register constraint in
asm" (MIPS `HARD_REGNO_MODE_OK` refuses SImode in FPU registers), so an integer cannot come out of an `"=f"` operand.

What is controlled evidence and what is one function:

Controlled: tests/test_sn64.py compiles `__builtin_sn_round_w_s_to(o[0], v[0])` and checks one `round.w.s` whose source
and destination are the register `mfc1` reads, and an `sh` of the moved register. The score figures are one function.
