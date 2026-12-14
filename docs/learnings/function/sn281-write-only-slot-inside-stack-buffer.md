---
title: A write-only stack slot inside a local buffer is a store through the buffer (SN 2.8.1)
kind: function
compiler: sn-n64-281 -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64
evidence: verified
date: 2026-12-14
---

What the function (or case) looked like and the exact compiler and flags:

A 75-instruction N64 text-drawing function (SN 2.8.1, flags above) with a `char sp18[0x48]` buffer later filled by
`sprintfToBuffer`. Before the first draw call it loads a pointer from a table and passes it as the sixth argument
(`sw $v1, 0x14($sp)`), but the target also stores the same register to `0x58($sp)`, a slot inside the buffer
(`0x18 + 0x40`), and never loads it back. The saved best held the pointer in a plain local and scored 320: the
missing `sw $v1, 0x58($sp)` plus two scheduling rows (`li $a3, 0x19f` moved) that follow from it.

The source change, and the measured result before and after (scores, the judge used):

Writing the value into the buffer and passing it from there:

```c
*(s32 **)(sp18 + 0x40) = *(s32 **)(table + index * 4);
func_80039738(D_8008CEB0, 5, 1, 0x19F, 0x41, *(s32 **)(sp18 + 0x40));
```

320 -> 0 (fast_judge, then the app's compile_and_diff: linked bytes identical). The buffer is addressable, so the
store survives at -O2 while cse forwards the stored register to the argument (no reload).

Failed experiments that would otherwise be repeated:

- A struct local `{ char buf[0x40]; s32 *p; s32 pad; }` in place of the array, with `.p` assigned and passed: 545.
  Keep the array and store through a cast.
- `prove_chain --families all` (368 children) found nothing: `write_only_stack_record` makes a *new* record
  (which grows the frame) and its statement parser wants `*(T *)` without spaces.

What is controlled evidence and what is one function:

One function (func_8002B3EC in an N64 bowling game). The decomp-repair `write_only_stack_record` family gained a
child for this shape: a write-only slot that lies inside an existing `spNN[...]` array is written through the array.
