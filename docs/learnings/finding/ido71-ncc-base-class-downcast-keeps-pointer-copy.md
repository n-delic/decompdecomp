---
title: IDO 7.1 NCC keeps a pointer copy when the source is a base-class local downcast to the derived class
kind: finding
compiler: ido-7.1-ncc -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: controlled
families: [ido_nested_masked_call_global_and_result_locals]
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags:

A 321-instruction N64 function of a flight game, five blocks of calls and two pairs of virtual calls, then a loop over a
list of object pointers. The target loads one pointer into two saved registers, `lw $s0, K($s1); move $s2, $s0`, and
the vtable entries are `{s16 delta, s16 index, fn}` (`lh 0x60($s0); lw $t9, 0x64($s0)`), so the source was C++. In C
under ido-7.1 the best was 335, with a `do { } while (0)` and an always-true `if` around the copy.

The source change, and the measured result before and after (scores, the judge used):

`fast_judge.py`, ido-7.1-ncc, flags above:

1. Structs with virtual methods, the vtable pointer in a base struct that holds only the padding before it, the loop as
   `for (i = 0; i < arg0->count; i++)` over `arg0->list[i]`, one local for each object: 1740; declarations in the order
   of the frame homes 1715. The loop counter's register and spill were right from here on.
2. The copy: `Vehicle *v; ... obj = v;` is propagated away by uopt (1715). `Obj *v; ... obj = (Vehicle *) v;`, with `Obj`
   the base of `Vehicle`, keeps `move $s2, $s0`: **180**, order rows only.
3. `flag = 1; g(obj, f(4, G) & 0xFF);` with `G` a `u8` global: the target has `lui %hi(G)` before the flag's `li`, and
   `andi $a1, $v0, 0xFF; jal g; move $a0, $s2`. `u8 a = G; flag = 1;` on one line (120 alone) and the result in a `u8`
   local with an empty test before the call (60 alone) give **0**. The empty test keeps the local from being forwarded
   into the argument; it emits nothing. It is scaffolding, not evidence of the source. decomp-repair rule
   `ido_nested_masked_call_global_and_result_locals` (RetroReversing/decomp-repair#5063) writes both.

How step 3 was found: `NCC -S` gives ugen's output with its `.loc` lines; every order of the four instructions and their
line numbers was assembled with `cc -c`, and the orders that gave the target's said what the source had to do.

Failed experiments that would otherwise be repeated:

- The copy with both locals of one type, chained (`obj = v = E`), reversed, or both loaded from the list: 1715, 1625, 195.
  On the finished source, `v` as `void *`, `u8 *` or an incomplete struct pointer with a cast: 1400;
  `(Vehicle *) (Obj *) v` with `v` still a `Vehicle *`: 27.
- Step 3 by `#line` alone (27 combinations), by an inline helper or method, by `s32`/`u32` locals, or by any mix of
  `u8`/`s32`/`u32` prototypes: 165 or worse. `-g3`: 1040; ido-5.3-cxx: the same scores as ido-7.1-ncc.
- The vtable pointer in the same struct as the members after it: NCC puts it at the struct's end. A virtual call on an
  embedded member (`p->player.f()`) is resolved statically; `(&p->player)->f()` is virtual.

What is controlled evidence and what is one function:

The copy is controlled (one change each way on one source, seven spellings), on one function. That uopt propagates the
same-type copy is read from its output, not its source.
