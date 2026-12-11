---
title: A word parameter masked with 0xFFFF at several reads: hold it once in a u16 local
kind: finding
compiler: SN GCC 2.7.2 (sn-n64-272-0001) -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: verified
date: 2026-12-11
---

What the function looked like and the exact compiler and flags: an N64 animation sampler (243 instructions) taking
`(anim, s32 time, s16 part)`, where `time >> 16` is the frame and the low half is the interpolation fraction, written
`time & 0xFFFF` in about a dozen interpolations. Profile `sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float`.
The target copies the parameter early (`move $a3,$a1`), keeps the frame in the parameter's register
(`sra $a1,$a1,16`) and masks the copy once into a saved register (`andi $s3,$a3,0xffff`).

The source change, and the measured result before and after: saved best 190 (with an unused `f32` parameter that
pushed `time` and `part` into the wrong registers). Dropping the unused parameter (`unused_parameter_drop`): 200.
Replacing every `(time & 0xFFFF)` by a `u16 frac = time;` local declared after the other locals: 0 (exact judge,
byte-identical). Edit list: drop the phantom parameter (190 -> 200), `u16 frac = time;` + reads of `frac` (200 -> 0).

Failed experiments that would otherwise be repeated: `s32 t = time;` as a word copy (200), `frac = time & 0xFFFF` as a
word local, `time &= 0xFFFF`, moving the `D_801BE110` store (200 to 1400), and `prove_chain --families all` from the
190 start (no child below 190).

What is controlled evidence and what is one function: one function, judged exactly; the register-allocation reason (a
narrow local gives the masked value and the parameter's copy pseudos that the bare mask never made) is a hypothesis
from the register diff, not read from the `-da` dumps. The decomp-repair family `param_mask_halfword_local` emits
the rewrite (a word parameter with at least two reads of the same `& 0xFFFF` / `& 0xFF`, never written).
