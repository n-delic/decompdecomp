---
title: IDO literal KSEG0 address versus named global, and an untouched argument register
kind: function
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: observation
date: 2026-12-07
---

What the function (or case) looked like and the exact compiler and flags:

A 26-instruction N64 function (IDO 7.1, flags above) that bounds-checks an index, calls a printf-style error
reporter on failure, and otherwise passes the address of a field of record `i` (stride 0x78, field 0x30) in an array
reached through a pointer global, plus `$a1` untouched, to a callee. The target keeps `arg0` in `$a2` and never
writes `$a1` before `jal`.

The source change, and the measured result before and after (scores, the judge used):

The app's fast judge (`fast_judge.py`, same score as the app), from the saved best (30):
1. `copy_matrix(..., arg0)` -> `copy_matrix(..., arg1)` with `s32 arg1` added: 130 alone.
2. With it, the error call's repeated last argument dropped (`h(fmt, arg0, arg0)` -> `h(fmt, arg0)`, prototype
   trimmed): 10. Family `untouched_slot_argument_param` (combined child).
3. `*(s32 *)0x802508D0` named `extern s32 D_802508D0;`: 510 alone (the index's `sll` is scheduled before the `lui`).
4. With it, `(D + i * 0x78) + 0x30` -> `(D + 0x30) + i * 0x78`: 0. Family `kseg0_address_symbol` (second child).
   `extern Rec *D_802508D0; D_802508D0[i].m` is also exact.

With the literal address, every spelling (cast forms, `(Rec **)`, index-first, operand orders, a local for the base:
24 variants) stayed at 25 or 10: the loaded word took its own temporary (or `$v0` as a local) where the target reuses
the `lui`'s register. Hypothesis, not checked in the compiler source: IDO treats a literal address and a symbol
reference differently when it allocates the load.

Failed experiments that would otherwise be repeated:

- ido-5.3 under the same flags: identical scores (25/10) for the literal forms.
- `prove_chain --families all` from the saved best: no improving child (the two steps of each pair are worse alone).
- A local `p = *(Rec **)0x802508D0` puts the word in `$v0` (10).

What is controlled evidence and what is one function:

One function. The `untouched_slot_argument_param` and `kseg0_address_symbol` unit tests reproduce the shapes; the
chain 30 -> 10 -> 0 was judged with the app's judge on this function only.
