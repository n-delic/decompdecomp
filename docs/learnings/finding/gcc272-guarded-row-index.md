---
title: SN GCC 2.7.2 guarded loops can carry a signed row index in the high half of a word
kind: finding
compiler: SN GCC 2.7.2
evidence: observation
date: 2026-12-11
---

In an N64 display-list helper, a guarded do-loop follows unsigned halfword
links. Each index is sign-extended before comparison with a negative
sentinel and before indexing the next row. The target uses a left shift by
16 to carry the value. An arithmetic right shift feeds the sentinel branch,
and the same shift is repeated in the branch delay slot to feed the body.

The function's compiler profile was
`sn-n64-272-0001 -G0 -mips3 -O1 -mgas -meb -mhard-float`. The local replay
also reported this compiler's default `-mfp64`.

The initial score was 5882. Rebuilding the byte, halfword and word tables as
record arrays with the observed strides brought it to 1449. Keeping byte
offsets in pointer arithmetic brought it to 3842 when the accesses were
spelled as casts and dereferences. The typed arrays provided a second shape
for the compiler to use.

The following shape scored 515 with the typed arrays. It keeps the shifted
word live across both tests and extracts the signed value again when the
body starts.

```c
guard = (s32)((u32)first << 16);
shifted = guard;
guard >>= 16;
if (guard != -2) {
    do {
        index = shifted >> 16;
        /* use index and load next */
        shifted = (s32)((u32)next << 16);
        guard = shifted >> 16;
    } while (guard != -2);
}
```

A direct `(s16)` comparison at each edge omitted the shifts. A while-loop
with a shifted carrier and a separate extraction for the body scored 610.
Spelling the first row pointer as an integer sum of the base and the stride
product reached 40. Widening the initial link temporary to `u32` then reached
35, with seven differences in register allocation.

These scores come from the exact local ROM judge for one function. The
controlled Rust tests check that the source rewrite preserves the original
index type when the loop body modifies it, and skips loops that can bypass the update or use the index after the loop.

Widening the backedge link temporary to `u32` removed two more differences
(score 25). The final change used the body's index local for the first
comparison and as the sentinel at the backedge. A second local held the
sentinel at entry and the sign-extended index at the backedge. Keeping
separate temporaries for the first and next link reads gave score 0 across
all 140 instructions.

At score 25, the allocator assigned the initial shifted index to `$v1`
and the sentinel to `$v0`. The target used the opposite assignment. Reversing
the comparison alone did not affect the score. The compiler's local-alloc
dump places the competing values in the same basic block. The role exchange
changes which values are simultaneously carried by each local, which may
explain the result.
