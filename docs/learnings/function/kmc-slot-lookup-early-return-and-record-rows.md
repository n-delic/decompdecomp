---
title: A slot lookup's guarded update is an early return, and its stride-6 table a declared record array (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

An 89-instruction N64 sound-slot lookup (KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2`). It searches a 12-entry table of
`{s16 id, a, b}` for an id, takes a free slot (`id == -1`) when the id is missing, and when the slot's two values differ from
the arguments sends three sound commands and stores them. The m2c draft (865) read the table as three `char` externs
(`D_801347A0`, `D_801347A2`, `D_801347A4`) through a byte offset stepped by 6 beside the counter. It had m2c's staged
`var_v0 = var_s0 * 2` in both arms of the free-slot `if` with `temp_a0 = (var_v0 + var_s0) * 2` at the join (the target's
delay-slot `sll`). Its parameters were `s32 arg0, s16 arg1, s32 arg2`, and the update was wrapped as
`if (A != arg2 || B != arg1) { ...; } return var_s0;`.

Four things differed: arg2's compare had no `sll 16; sra 16` (the target extends both arguments at their compares and passes them
raw to the commands and stores); after the calls the target rebuilds `found * 6` from a `move $v0, $s0` copy where ours kept it in
a saved register; the post-loop block's registers; and the loop's table read (target `lui $v0, %hi(D); addu $v0, $v0, $a0;
lh $v0, %lo(D)($v0)` off a byte offset in `$a0`).

The source change, and the measured result before and after (scores, the judge used):

```c
typedef struct { s16 id; s16 a; s16 b; } Ent;
extern Ent D_801347A0[];

s32 func(s32 id, s32 b, s32 a) {
    s32 found = -1, freeSlot = -1, i;
    for (i = 0; i < 12; i++) {
        if (id == D_801347A0[i].id) found = i;
        if (D_801347A0[i].id == -1) freeSlot = i;
    }
    if (found == -1) {
        found = freeSlot;
        D_801347A0[found].id = id; D_801347A0[found].a = -1; D_801347A0[found].b = -1;
        if (found == -1) return 0;
    }
    if (D_801347A0[found].a == (s16)a && D_801347A0[found].b == (s16)b) {
        return found;
    }
    acquire(); push((id | 0x4000) & 0xFFFF); push(b & 0xFFFF); push(a & 0xFFFF); wake();
    D_801347A0[found].a = a;
    D_801347A0[found].b = b;
    return found;
}
```

0 in the app's `compile_and_diff` (865 -> 850 -> 0). On m2c's form, each edit's score alone and in combination (`fast_judge.py`):

| edit on the saved best | alone | combined |
|---|---|---|
| early return for the guarded update | 780 | |
| both parameters `s32`, compared as `(s16)` (or both `s16`: same score) | 590 | with the return: 505 |
| m2c's reused `var_v0` web split (the arm's `* 6` its own local) | | 395 |
| `var_s0 * 6` written once for the staged `* 2` / `(t + s) * 2` | 1105 | 60 |
| the table `extern s16 D_801347A0[][3]`, loop read `D_801347A0[i][0]` (other uses `(char *) D_801347A0 + ...`) | | 0 |

The early return is what makes the target rebuild the index after the calls: as the `if`'s arm, cse shares `found * 6` between
the test and the stores and keeps it in a saved register across the calls.

Failed experiments that would otherwise be repeated:

- The loop's read as a byte sum off the counter (`*(s16 *)(D + i * 6)`, decomp-repair `counter_companion`): 660 from 60, because
  loop.c folds the symbol into its pointer (`lui; addiu` hoisted, `lh 0($a0)`). These stay 660 too: `((s16 *) D)[i * 3]`,
  `((Ent *) D)[i].id` on a `char` extern, `(*(s16 (*)[12][3]) D)[i][0]`, `(*(Ent (*)[12]) D)[i].id`, and a byte sum on an `Ent`
  declaration. The read must be an element of the declared array (request 1797902344-8aa2 has the same finding on another
  function).
- A pointer `e = &D[found]` for the compare: 1595. `i = found;` before the stores, a static inline setter, or a static inline sender
  for the command block: 850 each (cse still shares the index).
- `s16` parameters with no early return: 1000 (`(s16) a` becomes a saved-register pseudo that the push reuses).

What is controlled evidence and what is one function:

One function, verified in the app. `local_split_new` (decomp-repair `local_split_reuse`) also offers an unfaithful split of
m2c's `var_v0` here (it renames the arm's second definition that the join still reads). The greedy chain prefers it
(675) and stalls at 305; from the faithful child it reaches 60 (repair request 1797922208-6b46).
