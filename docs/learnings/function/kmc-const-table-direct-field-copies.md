---
title: Field loads hoisted above the stores are direct copies from a const table, not m2c's temporaries (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

An 88-instruction N64 batch spawner (KMC GCC 2.7.2, `-G0 -mips3 -mgp32 -mfp32 -O2`, the function's own profile): a
loop over a table of 0x28-byte spawn records calls the actor allocator, copies seven record fields into the new actor
(two of them only when they are `>= 0`), calls a display refresh, runs an optional init callback (freeing the actor and
returning the first one when it answers 0) and links each actor to the previous one. Right after the allocator's `jal`
the target loads all seven fields before any store (`lw 0x1c; lw 0x18; lhu 0x10; lhu 0xc; lhu 0x12; lh 8; lhu 0xe;
move $s0,$v0; move $v0,$t1; sb; sh ...`), and its frame is 0x50 where every candidate with temporaries had 0x48.
m2c, and a typed rewrite that followed it, held each field in a temporary so the loads come first. Saved best 2806.

The source change, and the measured result before and after (scores, the judge used):

App judge worker (`fast_judge.py`), then the app's `compile_and_diff`, which recorded the match.

| step | score |
| --- | --- |
| m2c's saved best (temporaries, `M2C_FIELD` reads through a cursor) | 2806 |
| typed records, the record read as `spawn[i].f` (a pointer walk split the cursor into two givs and `$fp`: 4057) | 750 |
| m8's temporary `s32` (its `lh`), and `if (i == 0) first = a; else prev->next = a;` (`bnel` polarity) | 190 |
| two temporaries' loads exchanged (`repeated_block_order_swap_one`) | 165 |
| the table pointer `const` alone (`const_read`) | 165 |
| `const` and only the m8 read written at its use | 65 |
| `const` and every temporary written as a direct copy, `actor->f = spawn[i].g;` | 0 |
| every direct copy without `const` | 1635 |

Why (read from the toolchain's gcc-2.7.2-kmc-source): sched.c's `true_dependence` returns 0 for a read of
RTX_UNCHANGING_P memory against a store that is not (line 828), and a read through a `const` record pointer is such a
MEM. So sched1 hoists the copies' loads above the stores by itself; without `const` every store fences the next load
(the 1635 above interleaves `lw`/`sh` pairs). The direct copy also places the conditional field's load next to its
`>= 0` test, so combine merges the load with the test's sign extension (an `lh`, a `move` to the halfword copy that is
stored, as for the other conditional field) and leaves the extension's pseudo as a lone USE, which reload gives an
unaccessed 8-byte slot: the target's frame is 0x48 plus that slot. combine.c's `can_combine_p` refuses to move a load
across an intervening store unless it has a REG_EQUIV note, so with a temporary loaded before the stores neither the
`lh`/`move` nor the slot can appear. Hypothesis for the general rule, observed on this function: a block of field
loads that the target issues before a run of stores to a fresh object means a `const` source pointer read directly
in each store, not temporaries.

Matched source shape (`s16` parameters, no casts needed; the `(s16)x` spelling with `s32` parameters is also exact):

```c
for (i = 0; i < count; i++) {
    actor = spawnActor(spawn[i].kind, x + spawn[i].x, y + spawn[i].y);
    actor->m18 = spawn[i].m1C;
    /* ... four more direct copies ... */
    if (spawn[i].m8 >= 0) {
        actor->m14 = spawn[i].m8;
    }
    /* ... */
}
```

Failed experiments that would otherwise be repeated:

From 190, before `const` was found: entry guards for the frame (`if (i < count) do`, `while`, `for (; i < count; ...)`,
`count > i`; the loop-guard slot finding did not apply here: all 190 or worse), m8 as `s16`/`s32`/`int` at each of seven
load positions (190 at best), m8 and the next conditional field sharing one local (`s32` 645, `s16` 985), `(s16)m8 >=
0`, `m8 > -1`, `(u16)m8` stores (190), and the field re-read at the store with the temporary kept for the test (280).
`prove_chain --families all --max-judged 0` from 190 found only the load swap (165) and nothing in the next 1237
children: `const_read_inline` makes no child because it takes only top-level initialised declarations whose reads
name nothing but pointer parameters (repair list request 1797945062-453d extends it).

What is controlled evidence and what is one function:

The sched.c and combine.c rules are read from the compiler's source; the scores are one function. The frame slot
from a combine-left USE matches docs/learnings/finding/unused-spill-slot-from-folded-loop-entry-compare.md.
