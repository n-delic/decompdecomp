---
title: narrow complement and operand order
kind: finding
compiler: SN GCC 2.8.1 (sn-n64-281) -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64
evidence: verified
date: 2026-12-13
---

What the function (or case) looked like and the exact compiler and flags:

An N64 game's controller-read loop (77 instructions) under SN GCC 2.8.1 `-G0 -mips3 -O2 -mgas -meb -mcpu=VR4300
-mhard-float -mfp64`. The newly pressed buttons are `held & ~previous`, both `u16` locals; the target writes
`nor $v0,$zero,$a3; and $v0,$v0,$v1` (complement first) where the natural C gave `and $v0,$v1,$v0`.

The source change, and the measured result before and after (scores, the judge used):

`D_down[i] = cur & ~prev;` scored 5 (fast_judge, one register row). `prev = ~prev; D_down[i] = prev & cur;` was
exact, and so was `m = ~prev; D_down[i] = m & cur;` with a `u16 m`. The app's compiler trial confirmed it and the
function matched with that per-function profile. Hypothesis (from the combine dump, not the compiler source): the
`and` keeps the `(subreg:SI (reg:HI cur))` operand first while `~prev` is an SImode pseudo, so the C order is
ignored; once both operands are narrow locals, the C order decides. Repair family: `complement_operand_inplace`
(decomp-repair).

Failed experiments that would otherwise be repeated:

`~prev & cur` (5), `cur & (u16)~prev` (5), `s16`/`u32` for either local (5, or 205 for `cur`), `(cur ^ prev) & cur`
(205), `-mfp32` and plain `-G0 -mips3 -O2` (5), and a 400-child `prove_chain --families all` run (5).

What is controlled evidence and what is one function:

One function; the `m & cur` versus `cur & m` pair (0 versus 5) is the controlled part.
