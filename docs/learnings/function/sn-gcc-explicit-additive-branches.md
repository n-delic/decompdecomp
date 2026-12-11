---
title: Explicit additive branches in SN GCC
kind: function
compiler: SN GCC 2.8.1 (sn-n64-281) -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64
evidence: controlled
date: 2026-12-11
---

A 32-instruction N64 routine chose between two offsets added to the same
integer parameter, then used the narrow result in a shared tail. The saved
candidate assigned a default and overwrote it under a field test.

```c
pick = input + 7;
if (M2C_FIELD(state, s32 *, 8) == 0) {
    pick = input + 9;
}
```

The working source assigned the result explicitly in both arms and inverted
the condition so the former default came first.

```c
if (M2C_FIELD(state, s32 *, 8) != 0) {
    pick = input + 7;
} else {
    pick = input + 9;
}
```

The isolated ROM judge replayed the default-and-override form at 15 and
the Rust-generated explicit branches at 0. The three differing rows used
`$v1` where the target used `$v0`, in the two additions and the shared
halfword store. The compiler, flags and surrounding C stayed fixed. The
compiler pass responsible for the register choice remains unverified.
