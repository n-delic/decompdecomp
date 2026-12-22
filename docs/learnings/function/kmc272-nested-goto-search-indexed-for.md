---
title: m2c's nested goto search over a table of counted lists is two for loops, the outer one indexing the table (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 51-instruction lookup in an N64 racing game (KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2`): a global table of
pointers to counted lists (`list[0]` is the count, the names follow), searched with `strcmp` for a name, returning the
name or NULL. m2c wrote two guarded goto loops: the outer one walks a pointer `p = &G; .. p += 1;` beside its counter,
the inner one steps its counter before the call (`j += 1; if (strcmp(..) == 0) return ..; if (j >= *t) goto out;`).
The target's tells: after the call, `bnez $v0, back; addiu $s1, $s1, 1` (the inner step in the slot of the branch back)
with `j end; move $v0, $s0` for the return, and `lui $s5; addiu $s5` for the table set *after* the copied entry test
(`blez $v0`), not before it.

The source change, and the measured result before and after (scores, the judge used):

```c
for (i = 0; i < count; i++) {
    list = (&Table)[i];          /* or Table[i] with an array extern: the same bytes */
    p = list + 1;
    for (j = 0; j < *list; j++) {     /* step after the test, not before the call */
        name = (u8 *) *p++;
        if (strcmp(arg0, name) == 0) {
            return name;
        }
    }
}
return NULL;
```

Scores with the app's isolated judge (`fast_judge.py`, the function's own profile), confirmed 0 by `compile_and_diff`:

| state | score |
|---|---|
| saved best (m2c's goto loops with autopilot scaffolding) | 360 |
| m2c's form (scaffolding removed) | 466 |
| inner loop as `for (; j < *t; j++)`, outer still goto | 101 |
| outer loop as indexed `for`, inner still goto | 418 |
| both | **0** |
| both as `for`, the outer pointer walk kept (`p = &G; for (..; i++, p++) { t = *p; ..}` or `p += 1` at the end) | 340 |

The index matters because GCC 2.7.2's loop pass makes the table's cursor itself as a giv, initialised in the preheader
after the `for`'s copied entry test; a user pointer set before the loop is set before the test. The inner step after the
test (in the `for` header) is what reorg puts in the delay slot of the branch back.

decomp-repair #4142: `guarded_goto_count_for` site 3 (the signed form, step anywhere in the body) and the new
`goto_table_walk_index_for` (the outer loop) reach 0 from m2c's form in two steps. From the saved best they need the
autopilot's `late_zero` zero-holder and unused `volatile u64 scratch[1]` stripped too (repair list 1797909842-bae2).

Failed experiments that would otherwise be repeated:

- Do-while loops (m2c's guards kept, `do { .. } while (j < *t);`): 596 with the pointer walk or the index, 543 for the
  inner one alone; the target is a `for`.
- Inner `for (; j < *t; )` or `while (j < *t)` with the step left before the call: 360.
- The index in the goto form (outer loop not structured): 1321, loop.c makes no giv out of a goto loop.
- The extern's type (`extern s32 *D[]` against `extern s32 *D;` read as `(&D)[i]`) changes nothing.

What is controlled evidence and what is one function:

One function. The rows above are each one compile of that function; the claim that the giv's preheader placement
decides the `lui` position is read from the output, not from a dump of loop.c.
