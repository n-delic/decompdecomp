---
title: A literal argument the target keeps in one saved register across calls was set in both arms of a choice (KMC GCC 2.7.2)
kind: finding
compiler: KMC GCC 2.7.2 -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags:

A 223-instruction N64 set-up function, `gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2` (its own profile). Four calls in a row pass
the literal 4 as their fourth argument. The target sets it once, right before the first `jal` (`li $s0, 4`), and copies it at
every call (`move $a3, $s0`). It also keeps the table's address in `$s6` (`lhu $a0, 0x54($s6)` at each call) and copies the widened
parameters once (`move $s2, $s4`, `move $s1, $fp`). Its frame is 24 bytes larger than ours, with nothing in the extra bytes.

The source change, and the measured result before and after (scores, the judge used):

```c
    if (n < 2) {
        k = 4;
    } else if (n >= 2) {
        k = 4;
    }
    r->part[1] = f(table[0x2A], a, r->part[0], k, n, 1, b);   /* four of these */
```

| edit | score (fast_judge) |
| --- | --- |
| the literal 4 written in each call | 4694 |
| the choice above | 22 (every instruction right, the frame 8 bytes too small) |
| and the two neighbouring byte globals read as one array, `D[i]` and `D[i + 1]` | 0, and 0 in the app |

Why:

- cse folds a constant local back into every use. The join after the choice hides the value in cse2. The jumps around the equal
  arms are deleted before flow, so the calls end up in one block again and no instruction is left of the choice.
- The same join ends cse1's block. The calls therefore recompute the widened parameters, and cse2 turns those into the single copies.
  The first table read's `la` stays in a register for the same reason.
- The empty frame bytes are dead reload slots. `alter_reg` (reload1.c) gives 8 bytes to any pseudo whose `reg_n_refs` is not zero and
  that has no hard register. combine leaves such a pseudo when an address sum is merged into a load while the `la` it was built from is
  still used by a later read (see byte-arithmetic-table-reads-leave-a-frame-hole.md). Two reads through one base symbol therefore
  make one slot, and two symbols one byte apart make none. A test against a constant other than 0 (`n < 2`, `n == 1`) makes one as
  well, and `if (n)` does not. `Register N used 2 times ... ST_REGS or none` in the `.lreg` dump names each of them.

decomp-repair rule `shared_constant_argument_choice` writes the choice (4694 -> 0 in one child when the byte globals are already one array).

Failed experiments that would otherwise be repeated:

- A constant local of any width (`s32`, `s16`, `u16`, `s8`, `u8`) with every parameter width, with and without a `do { } while (0)`: 2220 at best.
- `-funroll-loops` on a counted loop of the four calls: it unrolls by two, and unrolls the function's other loop as well (13787).
- A loop that runs once around the calls: `for (j = 0; j < 1; j++)` stays a loop and loop.c hoists `table + 0x54` whole (8052);
  `j = 1; while (j) { ..; j = 0; }` dissolves in cse1 and keeps the table's address, but neither the copies nor the shared 4 (3655).
- `c ? 4 : 4` in the call: folded by the front end. `k = 4;` first and then the choice: 1776.
- Three real arms (`switch` with two cases and a default, or an `else if` on another value): the jumps survive to the output (4400 and up).
- A bare `do { } while (0);` before `if (b) { k = 4; } else { k = 4; }`: 82. The chain on one value needs no such fence.
- A dead `if (x) { table = 0; k = 0; }` after `x = 0; do { } while (0);` also hides the values (347), but it is scaffolding, and the frame stays short.

What is controlled evidence and what is one function:

The scores are one function. The slot counts (`.frame ... vars=`) were read from the same cc1 for each variant, and combine.c and reload1.c
say the same. Which test the original had is not known: any comparison that the first one already decides compiles the same.
