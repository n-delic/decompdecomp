---
title: IDO 7.1 -O2 coupled fence merge and stray trailing parameter drop
kind: function
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: observation
date: 2026-12-18
---

A 43-instruction N64 timer/state update (`func_80302A04` in `aero-fighters-assaul`) compiled with
`ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`.

The saved best (score 160) already matched 42 of 43 instructions using depth-3 `do { do { do { ... } while (0); } while (0); } while (0);`
fences around the two consecutive statements inside the `if` body:
1. storing `(f32) func_80207130(0, arg0)` into `arg0->p->0x18`, and
2. calling `func_80302BE8(arg0)`.

The sole remaining mismatch was `sw $a0, 0x18($sp)` in `jal func_80302BE8`'s delay slot (pushing `swc1 $f4, 0x18($t9)`
above the `jal`), whereas the target puts `swc1 $f4, 0x18($t9)` in the delay slot without re-spilling `$a0`.

Neither edit alone improved the score:
- Dropping the bogus m2c trailing argument `arg0` from `func_80207130(0, arg0)` -> `func_80207130(0)` (and its prototype)
  alone scored **160** (unchanged): the fence boundary between the two depth-3 `do/while(0)` blocks still forced IDO to
  re-spill `$a0` to `0x18($sp)`.
- Merging the two adjacent depth-3 `do/while(0)` fences into one block alone regressed **160 -> 1645**: keeping `arg0` as
  a second argument to `func_80207130` inside the merged depth-3 block raised `arg0`'s loop-weighted reference count so IDO
  promoted `arg0` into `$s0` (growing the frame from `0x18` to `0x20`).
- Combining both edits in one step went **160 -> 0** (exact match; retains the existing `do/while(0)` scaffolding from
  the saved best).

Failed single-edit experiments on the saved best: unwrapping only the second fence (160), reducing the second fence to
depth 1 or 2 (160), unwrapping both fences (1645), changing `func_80302BE8` return type to `void` (160), merging fences
with `void func_80302BE8` (1645).

Controlled and one-function evidence: one function.

Automated as Rust-only decomp-repair family `fenced_call_arg_drop_merge` (verified `160 -> 0` directly from `start/best.c`).
