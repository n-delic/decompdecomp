---
title: Move a default return assignment after the guard load in SN GCC
kind: function
compiler: SN GCC 2.8.1 (sn-n64-281) -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64
evidence: controlled
date: 2026-12-11
---

A 15-instruction N64 routine inspected a byte to choose the result. Its
saved source set a default in a one-shot block before the byte load and
then overwrote the result on one branch. Storing the default in the
other arm after the load kept the default out of the intervening code.

```c
flag = *address;
if (flag == 0) {
    result = 1;
    if (second_test) {
        result = 2;
    }
} else {
    result = 0;
}
return result;
```

| Source on the same SN GCC profile | Isolated ROM judge score |
| --- | ---: |
| Saved default and load inside the one-shot block | 15 |
| Open the block and keep the default before the load | 30 |
| Open the block and move the default between the load and the condition | 30 |
| Move the default into the else arm and keep the load inside the block | 230 |
| Open the block and move the default into the else arm | 0 |

The combined rewrite reached 0 both with and without the extra temporary
for the index multiplication. The load still executes once, the condition
and setup do not use the default, and the taken arm initializes the
result before any later work. The compiler pass responsible for the
different allocation remains unverified.
