---
title: A record element with a loop-invariant column is read through row and column pointers set at the loop body's head
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

## Symptom

An 84-instruction N64 track-path search (recursive, two counted loops over one table global). The saved best stood at
825 after 43 attempts. In the second loop the target reduces the whole element address to one stepped pointer, with
the column offset added once in the preheader:

```
move  $a3, $v1          <- &table, copied for the count reload in the loop
addiu $v1, $a3, 0x30    <- table + 0x30 (the rows' s16 array)
sll   $v0, $s0, 1       <- column * 2
addu  $a1, $v0, $v1     <- the stepped pointer's start
...
lh    $v1, 0($a1)
...
addiu $a1, $a1, 0x50    <- one row
```

Every spelling of `T.rows[i].arr[c]` (index, flat `[i * 40 + c]`, `(T.rows[0].arr + c)[i * 40]`, byte sums) kept
`sll` in the preheader but stepped `table + 0x30` and added the column inside the loop (`addu $a1, $t1, $a3`).

## Source change and measured result

Isolated judge (the app's judge worker), then the app's `compile_and_diff`:

| step | score |
| :-- | --: |
| saved best: copies of the count (`n = G;`), raw offsets from a local `s16 *base`, a guard over the second loop | 825 |
| the two data symbols (`count` at 0, a row table at +0x26) as one record extern, both loops bounded by `T.count` in the `for` test | 250 |
| the tail's record pointer inlined (`(arg0 << 4) + trackSlots`, the matched caller's spelling) | 235 |
| loop 2: `row = T.rows[0].arr; col = row + arg0;` as the body's first statements, element `col[i * 40]` | 0 |

```c
for (i = 0; i < T.count; i++) {
    row = T.rows[0].arr; col = row + arg0;
    if (col[i * 40] >= 0 && (best < 0 || best < col[i * 40]) && arg1 >= col[i * 40]) { *arg2 = i; best = col[i * 40]; }
}
```

Why (gcc-2.7.2-kmc-source, `passes.py` dumps):

- `loop.c`, `simplify_giv_expr`: a PLUS of two invariants is a giv term only when both are constants ("Both invariant.
  Only valid if sum is machine operand"). `i*80 + (table+48)` is a giv, `... + column*2` is not, so the column is added
  in the loop. As its own statement, `col = table+48 + column*2` is one movable insn moved to the preheader (after the
  `for`'s duplicated exit test), and `col + i*80` is a giv with a single register add value.
- With one statement (`col = T.rows[0].arr + arg0;`, 295, every instruction right) expand emits `column*2` before the
  constant; after sched1 its life is the shorter and local-alloc gives it `$v1`. global.c's `set_preference` takes the
  first operand of the giv's start sum, so the giv prefers `$v1`, the loaded element that conflicts with it avoids `$v1`,
  and the counter moves from `$a0` to `$a1`. The separate `row` statement emits the constant first: `column*2` gets
  `$v0`, and every register is the target's.
- The loop bound read from the global in the `for` test is what gives loop 1's `lh $v1; slt; beqz; move $a1, $v1`:
  loop.c hoists the test's load and cse2 makes it a copy of the entry test's load. A copied local (`n = G;`) has no move.
- The record extern matters because cse's related-value only relates constants of one `symbol_ref`: the target's
  `addiu $v1, $a3, 0x30` from the count's register needs the rows reached through the count's own symbol.

## Failed experiments

- the column pointer set before the loop, or stepped as its own variable (`p += 40`): 630 to 1245 (it is computed
  before the count test, or a second biv);
- a `do`/`while` under `if (count > 0)` with the pointer set in the guard: 537, every instruction right but the frame
  0x28 for 0x30 (the second `for` loop is what keeps the target's frame);
- a local `Track *base` with `(base->rows[0].arr + arg0)[i * 40]`: 405 (the 0x30 becomes the load's displacement);
- `col = arg0 + T.rows[0].arr` and other operand orders of the one statement: 295, all the same RTL.

## Evidence

One function; the controlled part is the last step (one edit, 235 or 15 to 0, and the one-statement form at 295 with
the same instructions). The giv rule is read from the compiler's source. Repair requests 1797921574-e5f0 (the
body-head column pointers) and 1797921574-6418 (the record extern), siblings of b788/390a and 4f92/6950/2518.
