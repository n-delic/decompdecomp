---
title: an empty printf-like stub spills from its last named parameter and keeps its buffer's frame
kind: function
compiler: sn-n64-272-0004 (SN GCC 2.7.2) -G0 -mips3 -O2 -mgas -meb -mhard-float; also gcc-2.7.2-kmc -G0 -mips3 -O2 -g
evidence: verified
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:

A 6-instruction N64 leaf nobody calls: `sw $a2, 8($sp); sw $a3, 0xC($sp); addiu $sp, $sp, -0x128;
addiu $sp, $sp, 0x128; jr $ra; nop`. Two agents called it hand-written, because the stores come before the frame. That
is what a `...` function does: its unnamed registers go to the caller's argument area first. It is a debug print whose
body was compiled out.

The source change, and the measured result before and after (scores, the judge used):

```c
void print(s32 x, s32 y, char *fmt, ...) {
    char buffer[0x128];
}
```

0 with the app's judge, and the same 0 under sn-n64-272-0004, sn-n64-272-0006 and KMC GCC 2.7.2 with `-g` (without
`-g` KMC fills the return's slot: 160). With two named
parameters: 100 (an extra `sw $a1, 4($sp)`). The spill run starts at the register of the last named parameter, so a
run from `$a2` is three named parameters. An unused array still gets its frame, so the empty
`addiu $sp, -N; addiu $sp, N` pair gives the array's size.

Failed experiments that would otherwise be repeated: four named parameters and `...` 100; four fixed parameters stored
into the array by hand 201; an empty body 400.

What is controlled evidence and what is one function: the parameter count was varied on one function under three
compilers. The names and the types of the first two parameters are a guess (nothing calls it).
`variadic_home_spill` refuses a run that starts above `$a1`; widening it is on the repair list.
