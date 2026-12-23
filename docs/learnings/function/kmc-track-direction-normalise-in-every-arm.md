---
title: Three stores of a shared vector normalise sink below the next statement's index: write the normalise in every arm (KMC GCC 2.7.2)
kind: function
compiler: KMC GCC 2.7.2 -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-23
---

An 866-instruction N64 function that works out a racer's track direction and its two side vectors: points read from
tables of `s16 x, y, z`, `f32 v[3]` vectors on the stack, `sqrt.s; c.eq.s; bc1t; jal` normalises and a cross product.
The saved best was an untouched m2c draft (19204).

**The change.** Rewritten from the target with the record types a matched caller already declares: 180 at the first
compile. What was left was one group. After the last normalise (`div.s` three times) the target stores all three
elements with `swc1` and only then starts the next statement's index (`sll; sra; sll; addu`). Ours put the index
first and the stores after it. The source had that normalise at the end of every arm, not once after the `if`/`else`:

```c
if (c) { ..; rotate(a, K, rec->right); NORMALISE(rec->right); } else { ..; NORMALISE(rec->right); }
```

180 -> 0. The app's judge says byte-identical. A copy in only the two outer arms is 0 as well.

**Why (inferred from the output, not traced in the compiler's source).** Each arm ends in the same instructions, and
jump2 merges them after the second scheduler has run. The join is then below the last `swc1`, so the scheduler never
had the stores and the index in one block.

**From the m2c draft**, cumulative: halfword reads m2c had typed `f32` 17504, the externs'
byte offsets as bytes 15228; typed records and point tables 14748; the NaN
retry folded 12201; the last call made in each leaf 10371; the third component read in each arm 7505; the call behind
the `goto` written once 5166; the cross products whole in one `f32[3]` 2607; one-use locals in place 1821; the
normalise in both arms 1561; each vector's stores together 240; one length local for every normalise 0. m2c had
declared the cross product as `f32 sp14[2]`, because element 0 (`swc1 $ft2, 0x10($sp)`) is never read.

Families: `vector_normalise_into_arms`, `odd_halfword_stride_read_width`, `interleaved_vector_stores_grouped`,
`goto_shared_tail_after_if`, `float_temp_merge`.

Failed experiments, from 180:

- `do { } while (0)` round the last normalise alone: also 0, but it is scaffolding. Round every normalise: 1410.
- A `static inline` normalise: 500 (the length no longer shares the square root's register).
- The position copied through a record pointer 1285, as a record assignment 2580, each difference beside its copy 1635.
- The fence round the statements after the normalise: 385. The racer number as `s32`: 707.

Controlled: the four rules, each run on the source just before its step, gave the scores 17504, 5166, 1561 and 240, and
`float_temp_merge` the last 0. The other steps were edits by hand. The compiler's reason is one function's evidence.
