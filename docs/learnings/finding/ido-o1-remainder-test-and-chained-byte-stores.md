---
title: IDO -O1 spellings that decide code with no other source change (remainder tests, byte chains, line splits, index forms, split switches)
kind: finding
compiler: ido-5.3 -g3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: controlled
date: 2026-12-21
---

## The functions and the compiler

Nine near misses of one N64 racing game that the lift sweep left (5 to 1931 under ido-5.3 `-g3 -O1 -mips1`), each closed by
the spellings below. Every exact source is exact under ido-7.1 with the same flags too; one (an initialised local array) scored
380 under 7.1 against 1 under 5.3. Judged with the app's judge worker (`fast_judge.py --toolchain ... --replace-flags=...`),
applied per function with a `compiler_experiments` trial and `suggest`.

## Source changes and measured results

- **A signed remainder tested against zero** (a controller-pak save routine, 800 -> 0): `if (((s32) x % 32) != 0)` folds to
  `andi; beqz`; the target keeps the sign fix-up (`bgez x; andi t, x, 0x1f; beqz t; addiu t, t, -0x20; beqz t`): the source was
  `if (x % 32)`. Every other spelling (`!= 0`, `!(... == 0)`, `0x20`, casts of the remainder) stays at 800. decomp-repair rule
  `remainder_test_implicit_nonzero`.
- **Chained byte stores** (a HUD fade, 620 -> 60): `andi $s0, $s1, 0xff` between stores is IDO keeping a chained assignment's value in
  saved registers, `c20 = c21 = c22 = o->bE1;` (innermost store first), not m2c's `register` temporaries; every unused declared
  temporary costs a frame slot (16). Rule `masked_temp_store_chain`.
- **Statements on one line or two** (`-g3` schedules within a line): `c22 = 0xFF; c20 = c21 = c22;` on one line put the store before
  the next base's `addiu` (60 -> 0); in another function `sp34 = 1;` and `G = 1;` had to be on separate lines (one line 360, two 300,
  the chain `G = sp34 = 1` 360).
- **Index spelling decides registers**: `i * 12` from a 12-byte record or `f32 (*)[3]` computes in place (`sll t0, t0, 2`); the
  target's `sll t1, t0, 2` is a flat `f32 *` indexed `[i * 3 + k]` (330 -> 0). A u16 table read `[i * 3]` takes a fresh register where
  the target's 6-byte record row `T[i].b` does not (515 -> 360). Two-index byte sums `G * 0x1E + i * 6 + D` are `D[G][i]` of
  `Rec6 D[][5]` (605 -> 0 at once).
- **Multiply operand order follows operand spelling**: `lbu * (f() * 3) * p->A8` kept `multu $t5, $t4` (target `$t4, $t5`) through all
  120 orderings and groupings of the factors with byte-offset spellings; a record member `((Ch *) p)->uA8`, the factors as
  `(f() * 3) * L * member` and the table element as an array element were needed together (5 -> 878 -> 55 -> 0).
- **A split switch**: m2c's `if (v < 5) { switch (v) {...} } else { if (v != 0x40) return; ... }` is one `switch` with `case 0x40`
  (IDO: `slti 5` to the table, then `beq 0x40`); the selector in `$s0` is IDO's (1470 -> 0).
- **Initialisers run first**: a local array initialiser's copy follows the scalars' zero stores in the target only when those scalars
  are initialised in their declarations as well (1135 -> 1; the last point is the overlay's .rodata padding, see
  /tmp/dd-mr-shared/waiting-for-reimport).

## Failed experiments that would otherwise be repeated

- An empty `if (arg0 != 0) {}` that the target keeps as `beqz $a0, next; nop` (a 139-instruction leaf, 200): every empty body is
  dropped (`;`, `(void)0`, `"x";`, `i;`, `arg0 = arg0`, `k = k`, `else {}`, `goto` to the next label, `switch` with one case, `?:`,
  `&&`/`||` expressions, `while`/`for` with `break`, `&& 0` with a body, static/extern/typedef declarations); `{ i = 0; }` keeps the
  branch with one extra store; a block-scoped `s32 x;` keeps nothing and grows the frame.
- The draft's "a branch below leaves the function" can be wrong: in one function every such branch went to a label inside it and an
  else arm's call was missing from the draft (1040 -> 0 once the control flow was read from the assembly).

## Controlled evidence and single functions

The remainder test and the byte chain are measured as single edits on their functions (each alone moves the score as stated); the
others are one function each.
