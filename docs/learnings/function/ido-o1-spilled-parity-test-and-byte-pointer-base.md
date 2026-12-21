---
title: IDO -O1 spilled parity test inlined as !(a % 2) with its frame home given to the next buffer, and an int base added first through a byte pointer (205 -> 0)
kind: function
compiler: ido-5.3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: observation
date: 2026-12-21
families: ido_spilled_test_temp_inline, ido_int_base_byte_pointer
---

## What the function looked like and the exact compiler and flags

An N64 puzzle game (IDO 5.3, `-O1`), a 230-instruction menu-text function: three `sprintf`s into three stack
buffers per arm of an `if` chain on a `u8` parameter, then three draw calls. m2c's draft and every later agent had

```c
    u8 sp70[0x10];
    register s32 temp_s0;
    register s32 temp_s1;
    register s32 temp_s2;
    int temp;
    u8 sp5C[0x4];
    u8 sp48[0x14];
    ...
        arg1 = arg1 - 4;
        temp = arg1 % 2;
        if ((temp == 0) && (arg1 / 2 < 0xA)) {
            temp_s0 = temp_s2 + ((arg1 / 2) * 0x18);
```

The saved best stood at 205 through seven Haiku sessions (12 compiles that reached the same diff): the target has a
`nop` in the delay slot of `bnez $t1` where ours stores the remainder, `sw $t1, 0x60($sp)`, and one `addu $s0`
with its operands swapped.

## The source change, and the measured result before and after

1. **The remainder was never a variable.** At `-O1` every plain local lives in its frame home, so `temp = arg1 % 2;`
   stores it. Inlined as `((arg1 % 2) == 0)` the front end folds the test to `andi $t1, $t0, 1; bnez` and the signed
   remainder's `bgez`/`beqz`/`addiu -2` sequence goes (765). `!(arg1 % 2)` keeps the whole remainder sequence and
   tests it with `bnez`, as the target does (`!((s32) arg1 % 2)` the same).
2. **Its 4-byte home belonged to the next buffer.** Dropping `temp` moves `sp5C` from 0x5C to 0x60 and `sp48` to 0x4C
   (frame rows only). IDO hands out homes top-down in declaration order (`sp70` 0x70, the three `register` locals
   0x64..0x6C, `temp` 0x60, `sp5C` 0x5C, `sp48` 0x48), so `u8 sp5C[0x8]` takes exactly the old `temp`+`sp5C` range:
   m2c had sized that string buffer to the 4-byte gap it saw. Growing it to 0x14 instead grows the frame. Edits 1 and
   2 together: 205 -> 5, the `addu` row alone left.
3. **Base first through a byte pointer.** `temp_s2 + ((arg1 / 2) * 0x18)` with both `s32` adds the scaled index
   first (`addu $s0, $t6, $s2`); `((arg1 / 2) * 0x18) + temp_s2` compiles identically. A pointer operand puts the
   base first: `(s32) ((u8 *) temp_s2 + ((arg1 / 2) * 0x18))` was exact, as were `(s32) &((Rec18 *) temp_s2)[arg1 / 2]`
   and `(s32) (((Rec18 *) temp_s2) + arg1 / 2)` with an 0x18-byte record. 5 -> 0, confirmed by the app's judge.

The library had none of the three: over the saved best no family removed `temp` (only `temporary_hoist` touched it),
and over the 5 state its 535 children rewrote the sum only as integer orders (`allocation_lever`,
`arithmetic_operand_order`). decomp-repair `ido_spilled_test_temp_inline` offers 1 and 2 as one child (and 1 alone,
`_plain`); `ido_int_base_byte_pointer` offers 3. `ido_record_element_index` is the same base-first fix for a global
byte pointer.

## Failed experiments that would otherwise be repeated

From earlier sessions' notes, all at 205 or worse: `s32 temp` vs `int temp`, folding the assignment into the test
(`((temp = arg1 % 2) == 0)`), swapping the `addu` operands in the source, `arg1 & 1` (665), a `do { } while (0)`
around the assignment (1745), `s8 arg1` (2265: the target loads it `lbu`). Inline `== 0` with the frame unchanged
or repaired: 765.

## What is controlled evidence and what is one function

One function. The folding of `x % 2 == 0` versus `!(x % 2)` and the integer-versus-pointer `addu` order were each
measured on this function only (a few variants each, every one judged by the app's own judge); the frame-home order
agrees with the other IDO `-O1` entries (`ido-o1-*` here).
