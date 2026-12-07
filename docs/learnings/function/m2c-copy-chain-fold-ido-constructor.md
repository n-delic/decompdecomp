---
title: m2c copy chain fold ido constructor
kind: function
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: observation
date: 2026-12-07
---

What the function (or case) looked like and the exact compiler and flags:

A 35-instruction object constructor in an N64 game built with IDO 7.1 (flags above): an allocator call returns
an object, and when it is not NULL an init call takes it and an argument, a halfword field is set to 1 and a
C++-style vtable call is made on an adjusted `this` (`vt->off + (u8 *)o + 0x50`); the object is returned.
The object is saved in one stack slot across the calls (`sw $v0,0x24($sp)` / `lw $a2,0x24($sp)`) and returned
from `$a2`.

The source change, and the measured result before and after (scores, the judge used):

m2c wrote the object as three locals: `temp_v0 = call(...); var_a2 = temp_v0; if (temp_v0 != NULL) { sp24 =
temp_v0; ...sp24...; var_a2 = sp24; } return var_a2;`. Folding `var_a2` and `sp24` into `temp_v0` (copy
statements and declarations deleted, the M2C_FIELD spellings kept) is byte-identical straight from the draft:
saved best 20 (the draft with an earlier family's `__repair_home0` scaffolding), draft without it 22, folded 0
(app's judge-worker, `fast_judge.py`). A typed-struct rewrite in the matched neighbour's style scored 5 with
`(u8 *)o + vt->off + 0x50` and 0 with `vt->off + (u8 *)o + 0x50` (the `addu` operand order; `commute_factor`
finds it). decomp-repair family `m2c_copy_chain_fold` (RetroReversing/decomp-repair PR 2741) emits the fold.

Failed experiments that would otherwise be repeated:

An earlier small-model run tried `sp24 = var_a2`, a single-variable version with the typed draft, passing
`temp_v0` to the call and returning `sp24` (all 30 or worse), and ido-5.3 / -mips3 profiles (30). Without the
fold, `prove_chain --families all` stalls at 20 (from the saved best) or 15 (`allocation_lever`, from the draft).

What is controlled evidence and what is one function:

One function. The fold is semantics-preserving by construction (each alias only ever copies the single-assigned
root), so it is safe to offer on every draft.
