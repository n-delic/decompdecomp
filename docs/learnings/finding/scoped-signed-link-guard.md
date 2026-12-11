---
title: a scoped signed link guard allocates the in-place shift
kind: finding
compiler: SN64 GCC 2.7.2 -G0 -mips3 -O1 -mgas -meb -mhard-float
evidence: verified
date: 2026-12-11
---

A 500-instruction N64 geometry update reads a 16-bit link, moves its shifted word into a separate body carrier,
and tests the sign-extended link against a negative sentinel. The target reuses the shift's input register for
the sign extension. The 25-point source put the sign-extended value and sentinel in the opposite registers.

Assigning the existing signed shift to a fresh `s32` local inside two one-shot scopes, then testing that result,
fixed the three guard operands and scored 10 in the app's linked judge. The raw word and its unshifted-copy
assignment retain the same relative order and data flow. The source has the form below.

```c
s32 signed_link;
/* The raw word and separate body copy are already set above. */
do {
    do {
        signed_link = raw_link >> 16;
    } while (0);
} while (0);
if (signed_link != END_LINK) {
    use_body_link(body_copy >> 16);
}
```

An unscoped assignment, one scope, and an explicit signed-short temporary each tied at 25. An ordinary direct cast
on the unsigned table read made GCC duplicate that observation with a signed load. A volatile read also changed
the preparation. Those forms did not preserve the original schedule.

The final 10 → 0 change reused a spent slot-offset temporary for the actual footer link shift. The existing
raw-word local was reused for the earlier, disjoint signed age projection. This kept the initial link's
in-place allocation while giving the footer its own register. All 500 linked instructions matched the
unchanged compiler profile. These are separate controls on one function, and the exact match uses one-shot
calculation scopes to affect allocation.
