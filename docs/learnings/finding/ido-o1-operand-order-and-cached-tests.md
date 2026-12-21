---
title: IDO -O1 -g3 operand order, guard placement and cached tests in an N64 racing game's overlays
kind: finding
compiler: IDO 5.3 -g3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: observation
date: 2026-12-21
---

## What the functions looked like

Ten functions of a multi-overlay N64 racing game, the sweep's best 1951 to 3956 (85 to 120 instructions), all at
`-g3 -O1 -mips1` with the standard flags; ido-5.3 was exact wherever 7.1 was (and in three where 7.1 was not).
Seven are byte-identical in fast_judge; four of them are recorded as matched, three wait for the overlay-data fix
(data after an overlay's code that the import names after other overlays), one stalled at 235.

## Source changes and measured results (fast_judge, ido-5.3 unless said)

- **The draft itself.** 390 functions of 18 segments of this game have `.L<address>_<segment>` branch operands and no
  label lines. m2c drafted every branch as a return: an else-if ladder of eight float clamps drafted as an empty `if`
  (8300 -> 0 by hand; the draft fixed in decompdecomp #7570, #7573: labels are placed on their instructions before m2c, and
  before the float-to-unsigned fence is read, whose rewrite drops the address comments).
- **A comparison's operand order picks the temporaries.** `for (i = 0; limits[i] < sp47; i++)` 155 ->
  `sp47 > limits[i]` 1 (the 1 is .rodata padding); `if (sum < 18062500.0f)` 1290 -> `if (18062500.0f > sum)` 0;
  `dist > 100.0` -> `100.0 < dist` 245 -> 235. The `if` cases are `relational_operand_mirror`'s; the `for` header is the
  new rule `for_test_operand_mirror` (decomp-repair #3974).
- **A guard that returns reloads what the nested form keeps.** The target reloads a pointer (`lw $t4, 0x3c($sp)`) after
  `x >= 0xFF`'s branch: `if (x < 0xFF) return; if (x < 0x162 || x >= 0x37F) {..}`, not one `&&` (680 -> 0). The reverse in
  another function: arg0 kept in a register across a mask test is the mask test as a nested `if (!(m & flags)) { .. }`
  (3150 -> 725), and an early `if (G != 0) return;` before an if/else-if where the target reloads arg0 (2900 -> 0).
- **The same `x != 0 && x != 1 && ...` chain, compiled two ways in one function.** The first reloads the field for each
  test, the second keeps it in one register and branches with `beqz` on it: the second writes its zero tests as truth
  values (`arg0->x14A && arg0->x14A != 1 && ...`), 725 -> 0; `!= 0U` changes nothing.
- **One-element pointer arrays.** `lui; addiu; lw 0($tN)` before each use of a sprite pointer is `extern Spr *D[]` read as
  `D[0]` (a plain pointer gives `lw %lo(D)`), with a chained `u8` store `a = b = c = d = v` for the four stores.
- **Counted copy loops.** The first loop with its entry test is a `for`; the second with none is
  `do { .. } while (++i < 0x1000);` (`i++; } while (i < N)` reloads i: 1165 -> 0).
- **Struct by value.** A colour interpolation returning `Color` (4 bytes, hidden `$a0`, `swl/swr` copy) and taking two
  `Color` by value in a1/a2 matched written plainly; m2c's pointer draft cannot get there (repair list 1797892208-bc23).

## Failed experiments (one function, func_801640B0, stalled at 235)

Its sister function (`/16.0f` for `/8.0f`) matched; here the sqrt argument reloads dx from its home
(`lwc1 $f6, 0x1c($sp)`) and squares dz first, ours keeps dx in `$f8`. No change: statements joined on one line,
initialised declarations, a local struct `{z; x}`, dz or dx assigned inside the argument (245, 287), a partial sum in
dist (330); `f32 d[2]` 1915; `volatile f32 dx` (not faithful, diagnostic) loads twice, 175.

## Controlled or one function

The operand-order, guard and loop-form rows are each one function, measured by changing only that edit from the
final source. The label findings cover every function of the 18 segments (counted from the project's assembly files).
