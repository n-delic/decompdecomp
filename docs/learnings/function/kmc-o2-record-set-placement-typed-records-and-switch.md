---
title: A record set's placement loop written typed from the target, not tuned from m2c's byte sums (KMC GCC 2.7.2 -O2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 324-instruction N64 setup routine, `gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2`. It stores its parameter to a
global (the active set), makes fifteen asset lookups (three return a handle stored to a word global, twelve fill
halfword tables through a 5th stack argument: `sw $s1, 0x10($sp)`, the `(s8)` bound as `addiu -1; sll 24; sra 24`),
then loops 8 times: `memset` a 0x30-byte matrix, `swc1 $fs0` of 1.0 at +0x0/+0x10/+0x20, copies a record's x, y, z
into +0x24..+0x2C, and switches on the record's `u32` type (`beq 2; sltiu 3; beq 1` and `beq 3`) to store
`allocSlot(handle, matrix, 3, -1, 0x8000)` or -1 into the record's `s16` id at +0x10 (one `sh` at the join, reached
by `j` from each arm). It ends with three `sw $zero` to float globals and `mtc1 $zero, $f12; jal`.

The saved best (7602) was m2c's draft: `extern char` symbols for every field (`D + var_s4 + G * 0xA0`, a float stored
through a `char *`), the compare tree with `goto block_10` into the `!= 3` arm, `s32 f();` for the float callee, and
case 1's id store lost.

The source change, and the measured result before and after (scores, the judge used):

Written once from the target, typed, it was exact at the first compile (fast_judge, then the app's
`compile_and_diff`: 7602 -> 0):

```c
typedef struct { f32 x; f32 y; f32 z; u32 type; s16 id; s16 pad; } PlacedRec;
extern PlacedRec SETS[][8];          /* the first field's symbol, 0x14-byte records, 8 a set */
extern f32 MATRICES[8][12];

for (i = 0; i < 8; i++) {
    memset(MATRICES[i], 0, 0x30);
    MATRICES[i][4] = 1.0f; MATRICES[i][8] = 1.0f; MATRICES[i][0] = 1.0f;
    MATRICES[i][9] = SETS[gActive][i].x;  /* y, z likewise */
    switch (SETS[gActive][i].type) {
    case 1: SETS[gActive][i].id = allocSlot(H1, MATRICES[i], 3, -1, 0x8000); break;
    case 2: ...  case 3: ...
    default: SETS[gActive][i].id = -1; break;
    }
}
```

The same steps from the m2c best, each judged with fast_judge: casts for the field widths (`*(f32 *)`, `*(u32 *)`,
`*(s16 *)`) 4280; case 1's store restored 4290; the compare tree as `switch` 2380; `void f(f32)` and `f(0.0f)` 2186;
the per-field symbols as the two typed arrays with a `for` on `i` 0. The two arrays are needed together: records typed
with the matrices left as byte sums is 2770.

Failed experiments that would otherwise be repeated:

- With m2c's byte sums GCC keeps `&id_symbol` in a saved register for the four id stores (frame 0x48, `$s7` saved);
  parenthesising the offset (`D + (i_off + G * 0xA0)`), one offset local, a record-pointer cast for the store alone,
  or the offsets as `i * 0x14` (2436) did not remove it. Only the typed record array did.
- Dropping the 5th argument of the lookups, as the call-signature check advised: the target stores it before every call.
- The library's chain from the best stops at 4900 (cap 400), from the switch form at 1790; `compare_tree_default_switch`
  gives no child while a declaration sits before the `goto` label in an arm (repair list 1797979599-1cf0, -d15d,
  -eb65, -58d2).

What is controlled evidence and what is one function:

One function: the exact typed source is verified by the app's judge. The step scores are fast_judge measurements on
this function only.
