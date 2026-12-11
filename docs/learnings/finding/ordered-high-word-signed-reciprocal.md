---
title: Ordered high word of a signed reciprocal product can retain the numerator register
kind: finding
compiler: SN Systems N64 GCC 2.7.2 (0001)
evidence: observation
date: 2026-12-11
---

With `sn-n64-272-0001 -G0 -mips3 -O1 -mgas -meb -mhard-float`,
ordinary signed 32-bit division by 250 formed the expected signed
reciprocal product. In two blocks of an N64 game, the linked code
formed the sign correction in a separate register from the numerator.
The original code overwrote the numerator register with its sign
after consuming the product high word.

A synthetic function with an indexed signed word read and a consumed
quotient gave the same 30 instruction words for ordinary division
and for this ordered high-word form, compared at a common address.
The input is dead as a full signed word after the multiply.

```c
union {
    long long signed_product;
    struct {
        signed int high;
        unsigned int low;
    } words;
} product;
signed int quotient;

product.signed_product = (long long)numerator * 274877907LL;
quotient = product.words.high >> 4;
numerator >>= 31;
quotient -= numerator;
```

This uses the pinned target's big-endian two-word representation of
`long long`, 32-bit two's-complement `int`, union member
reinterpretation and arithmetic right shift of signed values. Check
the compiler, byte order and layout before using the form. The maximum
absolute product is `2^31 * 274877907 < 2^60`, within signed 64-bit
range. Since `250 * 274877907 - 2^36 = 14`, multiplying an
input `n` and shifting gains an error of `14 * n / (250 * 2^36)`
before rounding. Its magnitude is strictly less than `1/250` for
every signed 32-bit input. For nonnegative inputs this leaves the
floor unchanged. For negative nonmultiples it cannot push the
floor below that of `n / 250`, since their fractional part is at least
`1/250`. Negative exact multiples floor one below the mathematical
quotient because the multiplier rounds up. Subtracting the original
sign word adds one on all negative inputs, giving signed truncation
toward zero in both cases.

The matching judge scored 80 → 70 when the form was applied after
the original signed load in the first block tested, then 70 → 60 when
applied independently in the other block. In each trial exactly two
32-bit words became exact, the sign shift and the subtraction that
consumed it. The remaining difference was an independent loop latch
that emitted the byte mask after the bound load pair. All 813 linked
instructions retained their positions.

An explicit wide right shift emitted an extra multiply-low read.
Taking the sign before consuming the signed high word in the union
control changed instruction order. Narrowing a local alone or adding
a C register hint changed or retained the unwanted allocation in this
game. Keep ordinary division where its code already matches. This is
one controlled compiler comparison and a measured partial improvement,
with the latch still open.
