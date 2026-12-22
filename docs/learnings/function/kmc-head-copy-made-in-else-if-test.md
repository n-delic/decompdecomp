---
title: KMC GCC 2.7.2 list unlink: the head copy is made in the else-if test it feeds
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 50-instruction N64 sound-record release: clear three fields, then (if a flag byte is set) unlink the record from a
singly linked active list, then push it on a free list. KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2`, the function's own
profile, no change. The m2c draft and every saved best wrote the walk's cursor before the head test:

```c
var_v1 = gActiveSoundRecords;
if (arg0 == gActiveSoundRecords) {
    gActiveSoundRecords = arg0->next;
} else if (var_v1 != NULL) {
loop: ...
```

The target loads the head into `$v0`, compares, and copies it in the delay slot: `lw $v0; bne $s0,$v0; move $v1,$v0`.
Ours loaded straight into the cursor's register (`lw $v1; bne $s0,$v1`) and had no `move`.

The source change, and the measured result before and after (scores, the judge used):

The copy made in the `else if`'s test, `} else if ((var_v1 = gActiveSoundRecords) != 0) {`, with nothing else changed:
215 -> 0 from the draft (`fast_judge.py`, then the app's `compile_and_diff`: matched, 50 instructions). Written before
the `if`, the copy is the value the compare reads, so the load goes into the copy's register. Made in the test, the head
is a value of its own that cse shares between the compare and the copy (a hypothesis from the instructions, not checked
in the cse dump).

The saved best (115) also had a search's `__repair_hoisted = arg0->next;` above the `if`, stored in the then arm:

| Edit, from the 115 best | Alone | Together |
| --- | --- | --- |
| 1. the head copy made in the `else if` test | 405 | 0 |
| 2. `arg0->next` read back in the then arm, the hoisted temp dropped | 215 | 0 |

decomp-repair rule `head_copy_into_else_if_test` (PR #4066) writes both: one site for the draft's shape, one for the
hoisted temp's (both edits in one child). The 0.6.716 library and a current build offered no child that improved
either start (729 and 601 children from `prove_chain --families all`, 94 and 104 from `decomprepair propose`).

Failed experiments that would otherwise be repeated:

- The walk as `while (cur->next != rec) { cur = cur->next; if (!cur) break; }`: 700. As `for (;;)` with a `next` temp:
  600 (`bnel`; jump threading merges the loop's NULL exit with the test after it). m2c's goto loop
  (`loop: next = cur->next; if (next != rec) { cur = next; if (cur != NULL) goto loop; }`) keeps the target's two
  separate `beqz` tests, so keep it.

What is controlled evidence and what is one function:

One function. Both the rule's children were judged exact; the rule makes no child for the matched source, or for a copy
the then arm reads.
