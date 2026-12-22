---
title: A record walk whose cursor starts at a field is a pointer to the record set before the loop's guard, and the guarded do-while is a for (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

An 85-instruction N64 loop over a table of 0x6C-byte records, KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2` (the
function's own profile). For each record with a non-negative id and a non-negative field it calls a setter with an
entry of a halfword table indexed by another field, sets a flag bit through a getter/setter pair when that field is one
of eleven values, and calls a third function when it is one of two. The target builds the table's address before the
loop's entry test and walks a register four bytes into it:

```
lui   $a0, %hi(TABLE)
addiu $a0, $a0, %lo(TABLE)
...
blez  $v0, .Lend
...
addiu $s0, $a0, 0x4          # after the guard
```

and reads the halfword table through a hoisted base (`sll 1; addu $v0, $v0, $s2; lhu $a1, 0x0($v0)`) straight into the
call's argument register, unextended. The frame is 0x28.

The m2c draft (autopilot's saved best, 1290 after 24 attempts) had the cursor at the first field it reads, inside the
guard, `void *p = &TABLE + 4;` on an `M2C_UNK` (a word pointer, so 16 bytes, not 4), the halfword table as
`(s16) *((F * 2) + &T)` on another `M2C_UNK`, the callee's matched prototype `void f(s16, s16);`, and m2c's `goto` loop.

The source change, and the measured result before and after (scores, the judge used):

Written from the target it was exact at once (app fast judge 0, then `compile_and_diff`: matched):

```c
void setSlotAnimFrame();          /* no prototype: the u16 goes unextended (lhu) */
s32 getSlotFlags(s16);            /* narrow: lh of the id's low half, offset +2 */
...
for (i = 0, p = TABLE; i < COUNT; i++, p++) {
    if (p->id >= 0 && p->f52 >= 0) {
        setSlotAnimFrame((s16) p->id, AnimTable[p->anim]);
        anim = p->anim;
        if (anim == 0x6D || anim == 0x73 || ... || anim == 0xAF) { ... }
        if (p->anim == 0x121 || p->anim == 0x122) { ... }   /* GCC's range test: lhu; addiu -0x121; sltiu 2 */
    }
}
```

The `||` chain of eleven literals is what gives the target's pairs of `xori; sltiu; or` before each `bnez` (fold-const
joins two simple compares with `|`); m2c's draft spells the pairs out and compiles the same.

Reduced to named edits on the m2c-shaped source (app judge, own profile):

| edit | score |
| :-- | --: |
| saved best | 1290 |
| table read typed by the target's `lhu`, `*(u16 *) ((u8 *) &T + (F * 2))` | 1140 |
| + the callee called with no prototype and the argument's `(s16)` dropped (each alone: 1140) | 1090 |
| the cursor as the record's start, `p = TABLE;` before the guard, every `(p + off)` as `(p + off + 4)` | 10 |
| the guarded `do { } while` as `p = TABLE; for (i = 0; i < COUNT; i++) { ...; p += 0x6C; }` | 0 |

The last 10 were the frame alone (0x20 against 0x28, every `sw`/`lw` of the saved registers): the guarded do-while
needs 8 bytes less frame than the `for` (the catalogue's "each pre-test `for` loop keeps 8 extra frame bytes"
hypothesis, seen again).

Library: `unknown_symbol_scaled_halfword_read` (decomp-repair #4255, the table read) and the second site of
`guarded_do_mid_step_for` (#4251, the `for` with a body that has blocks) are JSON rules; the cursor rebase
(repair list 1797926031-be27) and the unprototyped call (1797926281-cb9b) wait for a builder.

Failed experiments that would otherwise be repeated:

- Only moving the cursor's initialisation, offsets unchanged: `p = TABLE + 4;` before the guard 2168; `p = TABLE;`
  before and `p += 4;` inside 1978; `base = TABLE;` before and `p = base + 4;` inside 1978. The record-start pointer
  set inside the guard with the offsets +4: 460. Both parts are needed.
- The `(s16, s16)` prototype with any spelling of the argument gives `lh`, never `lhu`.

What is controlled evidence and what is one function:

One function, judged by the app (fast judge and `compile_and_diff`). The frame difference of the guarded do-while
against the `for` is an observation here, not traced to its pass.
