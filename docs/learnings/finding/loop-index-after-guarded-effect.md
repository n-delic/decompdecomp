---
title: Place the next-index increment after a guarded effect to recover a latch delay slot
kind: finding
compiler: SN Systems N64 GCC 2.7.2 (0001)
evidence: observation
date: 2026-12-11
---

In an 813-instruction N64 function compiled with
`sn-n64-272-0001 -G0 -mips3 -O1 -mgas -meb -mhard-float`, the last
record update used a byte index to calculate an offset. The loop
incremented its local index once, sampled and conditionally reset the
current record's timer, then masked the next index and compared it
against a newly loaded signed bound.

Two near matches isolated the latch. A staged bound read scored 60
and left the branch and its NOP exact, but linked the mask after the
bound's LUI/LW pair. The mask-first relational form scored 210 in a
scratch judge and had only two differing words. Delay-slot reorg
copied the common ANDI into the timer threshold branch's delay slot
and retargeted that branch past the original ANDI. The original ANDI
remained on the other incoming edges.

A read-only search for the original guard/NOP and shared byte-mask
shape found a matched loop in the same game. Its C incremented its
index after a guarded operation, and its linked code scheduled the
increment in an earlier guard's delay slot. Applying that placement
to the mask-first form produced the following source structure. The
names describe each role in the loop.

```c
offset = row_stride * (index & 255);
if (is_active(offset)) {
    /* Preserve the existing indexed read, increment store and reread. */
    if (timer_after_increment(offset) >= 16)
        reset_timer(offset);
}
index += 1;
if (signed_row_count > (index & 255))
    goto loop_body;
```

The calls shown here stand for the already present indexed operations.
In the matched C, the timer operations were inline byte accesses.
Every one uses the old-row offset calculated before the moved
increment. None reads or can change the automatic index, whose
address never escapes. Both active and inactive paths still take
one increment before the next-index mask, and the bound stays
after the conditional store.

This single move changed the mask-first candidate from 210 to 0 in
an isolated linked comparison. The saved app score went from 60 to 0
on the same profile. The linked increment retained its original
earlier delay slot, the threshold regained its original branch
destination and NOP, and the common mask preceded the bound
load. All 3252 linked bytes matched.

Equivalent threshold switches, an inlined timer helper and a direct
unsigned-byte cast on the final index all retained the copied mask
in their closest forms. The matched loop guided the source edit. The linked replay
verifies this particular source change on the pinned compiler.
