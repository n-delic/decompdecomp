---
title: A byte offset stepped by 6 over a renamed base and its D_ members is a record array; the nested count loop reads a declared record (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function looked like: a 56-instruction N64 menu-table fill (a leaf called by the save-slot picker). For each of
four save slots it counts the entries of the slot's buffer whose flag byte has neither bit 0 nor bit 1 set, then copies
four per-slot bytes into a 6-byte menu record and stores the count in its halfword. The saved best (490, m2c after
autopilot) kept m2c's form: a byte offset `var_a2 += 6` beside the counter `var_a3 += 1`, the stores written through the
base's renamed symbol (`menuItemTable`, 0x800E21F0) and its members' own `D_800E21F1..D_800E21F4`, and the inner count as a
goto loop over strength-reduced offsets (`var_t1 += 0x2300`, `var_a0 += 0x5DC`, `+ 0x5A1`).

The source change (exact judge, 490 -> 10 -> 0, submitted once):

- **Both tables as records, both loops as `for`, the stores in member order.** `typedef struct { u8 a; u8 b; u8 c; u8 d; s16
  n; } MenuItem; extern MenuItem menuItemTable[];` and the slot buffer as the record its matched caller already declares
  (`SaveSlot` with `SaveEntry e[5]`, `flags` at 0x5A1), then `menuItemTable[i].a = ..; .b = ..; .c = ..; .d = X[i] == 0; .n =
  n;` and the count as `if (!(f & 1) && !(f & 2)) n++;`. 490 -> 10.
- **`n = 0; for (j = 0; ...)` as `for (j = 0, n = 0; ...)`.** The target clears `$a1` (j) before `$t0` (n): KMC numbers the
  pseudos in written order. `j = 0; n = 0; for (; ...)` is exact too. 10 -> 0. This is decomp-repair rule
  `literal_init_into_for_header` (on main, not yet in the pinned v0.6.716).

Failed experiments that would otherwise be repeated:

- A statement-order grid over the best's five copy statements (120 orders, with and without the `do { } while (0)` fence):
  490 at best; five orders compile to identical instructions. The scheduler decides that block from the types, not the order.
- One step at a time inside m2c's goto loops is worse: the record destination alone 835, plus member order 1750.
- With the clean loops: stores in m2c's order 805 and 875; m2c's nested `n += !(f & 2)` instead of `&&` and `n++`, 460;
  byte-table destinations (`D_800E21F1[i * 6]`), 3990; byte-arithmetic slot reads, 1140. Every part is needed together.
- Declaration order of `i`, `j`, `n`, and `for (n = 0, j = 0; ...)`, leave the last 10.

What the permuter does now: `literal_init_into_for_header` makes the last step once the pin moves. `symbol_record_loop`,
whose description fits the first step, gives no child: it takes only `D_XXXXXXXX` names as a record's base, and here the
base is a renamed symbol. Requested on the repair list (1797912828-2518, a sibling of 4f92 and 1831).

One function: the scores are this function's.
