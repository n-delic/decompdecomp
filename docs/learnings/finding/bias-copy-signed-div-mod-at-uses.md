---
title: m2c's sign-bias copy of a power-of-two division: quotient and remainder at their uses
kind: finding
compiler: old_agbcc -mthumb-interwork -O2
evidence: observation
date: 2026-12-05
---

What the function (or case) looked like and the exact compiler and flags:

A 16-instruction setter of a GBA game (`old_agbcc -mthumb-interwork -O2`) that stores a value's low byte, its high
byte and a word: `adds r0, r1, #0; cmp r1, #0; bge; adds r0, #0xFF; asrs r2, r0, #8; lsls r0, r2, #8; subs r0, r1, r0;
strb r0, [r3, #3]; strb r2, [r3, #4]`. m2c drafts it as a biased copy:

```c
var_r0 = arg1;
if (arg1 < 0) {
    var_r0 += 0xFF;
}
temp_r2 = var_r0 >> 8;
M2C_FIELD(arg0, s8 *, 3) = (s8) (arg1 - (temp_r2 << 8));
M2C_FIELD(arg0, s8 *, 4) = (s8) temp_r2;
```

The source change, and the measured result before and after (scores, the judge used):

The saved best sat at 35 (seven register rows: the copy and the dividend in each other's registers) after 3,485
automatic trials. Written as the game's source, the division at its uses, it is exact (app judge, `compile_and_diff`):

```c
p[3] = x % 256;
p[4] = x / 256;
```

The remainder spelled from the quotient keeps the copy in the wrong register; only the expressions themselves give
gcc's own expansion, which biases a fresh copy and keeps the dividend where it came in.

Failed experiments that would otherwise be repeated:

- `signed_division` (the library's child): `temp_r2 = var_r0 / 0x100;` with the copy kept, 35 -> 35.
- Quotient and remainder as locals (`q = x / 0x100; r = x % 0x100;`, either order): 135, 270.
- `q = x / 256; p[3] = x - q * 256;`: 150; `x - (q << 8)`: 630.
- Both inlined but the saved best's `do { } while (0)` fence kept around the second store: 130. The fence must go.

What is controlled evidence and what is one function:

One function, judged in the app. decomp-repair `bias_copy_div_mod` proposes the inlined child (and the two local
forms) from the draft's shape; from the m2c draft its first child is the exact source.
