---
title: SN 2.8.1 display-list cursor run wants every command pointer taken before the stores
kind: function
compiler: sn-n64-281 -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64
evidence: observation
date: 2026-12-14
---

What the function (or case) looked like and the exact compiler and flags:

A 14-instruction N64 display-list helper in a bowling game (SN GCC 2.8.1, the function's profile above) that appends
two 8-byte commands (`0xE9000000, 0` and `0xB8000000, 0`) to a global cursor. The target loads the cursor once, copies
it to `$a0`, adds 8, copies to `$a1`, adds 8, and only then stores the four words; the cursor goes back in `jr $ra`'s
delay slot. The m2c draft (field views on the global plus one `temp + 8`) scored 335; `prove_chain --families all`
found no improving child among 87.

The source change, and the measured result before and after (scores, the judge used):

```c
CursorCommand *cursor = D_8009CC60;
CursorCommand *a = cursor++;
CursorCommand *b = cursor++;
a->w0 = 0xE9000000; a->w1 = 0;
b->w0 = 0xB8000000; b->w1 = 0;
D_8009CC60 = cursor;
```

335 -> 0 (fast_judge, then the app's compile_and_diff: byte-identical). Keeping m2c's `s32` return as a trailing
`return D_8009CC60;` also scores 0. decomp-repair `cursor_commands_taken_first` writes this from the target's stores.

Failed experiments that would otherwise be repeated:

- One block per command on a local cursor (`cmd = cursor++; stores; cmd = cursor++; stores;`): 420, the stores
  interleave between the cursor steps.
- Postfix on the global (`a = D_8009CC60++; ...; b = D_8009CC60++;`, the `asm_cursor_commands` shape): 590.

What is controlled evidence and what is one function:

One function; the shape (pointers taken first) matches the matched neighbour `func_800486EC`'s local cursor style.
