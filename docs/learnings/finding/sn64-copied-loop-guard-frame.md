---
title: Copied loop guards can reserve stack slots in SN64 GCC 2.7.2
kind: finding
compiler: SN64 GCC 2.7.2 (sn-n64-272-0001) -G0 -mips3 -O1 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-11
---

A large N64 function's linked code matched from the end of the prologue through the start of the epilogue, but its
frame was `0x90` bytes and the target's was `0x98`. The compiler's final machine code can hide the reason for this
difference. For a top-tested signed counter loop, the jump pass copied the initial comparison into the entry guard.
With the counter initialized to zero, combine replaced the copied `slt` and branch with a signed `blez`. Combine
retained a `USE` of the comparison pseudo after eliminating its definition. Global reload put that `USE` in a stack
slot. The slot consumed an eight-byte frame unit and emitted no load or store.

Keep the original zero-trip behavior and the same count reads when changing a guarded do-while to a top-tested
loop. One loop used an unsigned half-count. Writing the unsigned shift inside the signed loop comparison
(`i < (s32)(count >> 1)`) let the jump pass copy the shift along with the comparison. Combine then produced the
target's signed exit and left the dead `USE`. The equivalent explicit entry guard already expanded to a direct
signed branch and left no such slot.

A separate loop compared a byte field against a mode constant. Initializing a signed word local inside the loop
let loop motion place its value after the copied entry guard. Global reload discarded the early assignment and
rematerialized the constant at the comparison. Assigning the word local before the loop retained it in the target
register but placed it before the entry branch. Declaring the actual mode as an unsigned byte initialized inside
the loop gave the target placement on the successful edge after the branch and its delay slot.

The exact-body control scored 22 with the smaller frame. The exact-frame control scored 60 with only the entry
branch, its delay slot and the mode load in the wrong order. Combining the in-loop byte initializer with the
top-tested half-count loop preserved seven copied-guard slots and scored 0. The independent judge replay matched
all 5,488 linked text bytes and all three dispatch tables under the same compiler profile. The accepted source
used ordinary locals and added no stack accesses.

Other attempts narrowed the search. Caching a signed count in the nested loop that starts at one retained the
smaller frame and added 16 bytes of text (647). Giving an existing aggregate copy a named snapshot grew the frame
by 16 bytes but emitted extra accesses (1,428). Sharing a source-level Boolean between an explicit main guard and
the loop grew the text by 12 bytes and left the frame at `0x90` (582). Reusing the Boolean result of a separate
conditional call guard similarly left the frame unchanged and added four text bytes (732).

These are measured variants of one function with pass dumps and a byte-identical app verdict. They do not establish
that every copied guard reserves space or that every byte comparison benefits from a narrow local.
