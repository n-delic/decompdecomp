---
title: A sign word and a value word stored side by side are one s64 store of the sign-extended value
kind: function
compiler: sn-n64-281 -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64
evidence: observation
date: 2026-12-14
families: sign_extended_word_pair_store, local_web_split, parameter_mask_hoist
---

What the function (or case) looked like and the exact compiler and flags:

A 22-instruction leaf in an N64 bowling game (SN GCC 2.8.1, the profile above) packs a 5551 colour from four
arguments, doubles it into both halfwords of a word and stores it into a 64-bit field of a record. The target ends
`or $v0, $v0, $v1; move $t1, $v0; sra $t0, $v0, 31; sw $t0, 0x98($a0); sw $t1, 0x9C($a0); jr $ra; nop`: the
`$t0:$t1` pair and the `move` are a DImode register pair, the sign-extension of an `s32` into an `s64`.

The source change, and the measured result before and after (scores, the judge used):

The saved best (305, the app's judge and `fast_judge.py` agree) stored the halves as two words:
`*(s32 *)((char *)p + 0x98) = (s32)both >> 31; *(u32 *)((char *)p + 0x9C) = both;`. That computes the sign into the
next free register and stores the value from where it is, with no `move`. Written as one
`*(s64 *)((char *)p + 0x98) = (s32)both;` it scored 110 (only register rows left). From there the library's
`local_web_split` (40) and `parameter_mask_hoist` (0) close it; by hand, the staged `temp` chain as one `u16`
expression with `arg4 & 1` as the first operand was exact:

    u16 c = (arg4 & 1) | (((arg3 >> 2) & 0x3E) | ((((s8)arg1 << 8) & ~0x7FF) | ((arg2 << 3) & 0x7C0)));
    *(s64 *)((char *)arg0 + 0x98) = (s32)((c << 16) | c);

decomp-repair `sign_extended_word_pair_store` writes the pair as the `s64` store and offers the chain after it as its
own children (one of them scores 0 from the saved best).

Failed experiments that would otherwise be repeated:

Earlier agents' "lo copy" variable for the low word and reordering the operand staging (305 both). The same
expression with `arg4 & 1` last scored 30.

What is controlled evidence and what is one function:

One function. The rule (a `(s32)x >> 31` word next to `x` one word higher is a sign-extended `s64`) is the C
semantics of a big-endian 64-bit store, so it should hold for every GCC MIPS target with 32-bit registers.
