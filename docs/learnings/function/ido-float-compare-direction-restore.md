---
title: a float test saved the wrong way round, restored from the target's c.lt.d and paired with a later mirror (IDO 5.3 -O1)
kind: function
compiler: ido-5.3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-21
---

What the function looked like: a 366-instruction animation step in an N64 puzzle game (IDO 5.3 `-O1`, the
function's own profile). After its calls it steps five `f32` globals and bounds each one against `f64` rodata
constants: `x = x + dx; if (((f64) x > D_K1) || (D_K2 < (f64) x)) { ... }`. The saved best (175, a search's) held
`(D_800DE010 < (f64) D_800D3164)` as the second term: a test that is true for almost every value, where the
target's `c.lt.d $f10, $f6` compares the converted global (`cvt.d.s $f10`) below the constant (`lwc1 $f6/$f7`), so
the game's test is `(f64) D_800D3164 < D_800DE010`. Earlier agents tried that term in the target's direction and
scored 240, so it was dropped as "worse" for a day of attempts.

The source change, and the measured result (fast_judge with the function's own compiler, then the app's
`compile_and_diff`, linked bytes identical):
- saved best: 175 (150 of it a `lui %hi(D_800DDFF4)` against `%hi(D_800DDFF0)` label row, the same high half; the
  app says linked labels don't count, and the row disappears at the match).
- the term restored, `((f64) D_800D3164 < D_800DE010)`: 240. Every row left is a float register one rotation off, from
  the next block on (`lwc1 $f7/$f6` against `$f11/$f10` for `D_800DE018`, `cvt.d.s $f10` against `$f6`).
- the next block's `if (D_800DE018 < (f64) D_800D316C)` mirrored to `if ((f64) D_800D316C > D_800DE018)` alone: 265.
- both together: 0. A four-alternative `grid.py` (16 compiles) found it once the first term was faithful;
  `prove_chain --families relational_operand_mirror` from the restored source finds it in one step (4 children).

IDO 5.3 hands out float temporaries in rotation through the whole function, so a test written in the other
direction shifts every later float register by one, and a later test written the other way round (same meaning)
shifts them back. Each edit alone is worse; the pair is exact.

Failed experiments that would otherwise be repeated:
- the restored term spelled `(D_800DE010 > (f64) D_800D3164)` (same meaning as the target's) with the same mirror: 260.
  The side written first decides the registers, so both spellings have to be tried.
- splitting the `||` into nested `if`s: 2250 (the branch layout changes: `bc1t` against `bc1f`).
- reordering the `D_800DDFF0` product, `f64` locals for the constants, `volatile` globals: 175, no change. The
  `%hi(D_800DDFF4)` row is a label, not a byte.

What is controlled evidence and what is one function: one function. decomp-repair `float_compare_direction_restore`
(Rust only, `REPAIR` with `rows`) offers it: it runs when a judge row shows a float `c.cond.fmt` whose two operands are
the target's exchanged, and offers each float comparison (a test or one `&&`/`||` term) in the other direction, both
spellings, alone and with each other float comparison mirrored. Its unit test asserts the combined child above.
