---
title: IDO -O1 forwards a stored global only when the block's pool doubles are literals; -g3 schedules within a source line; 5.3 versus 7.1 tells
kind: finding
compiler: ido-7.1 -g3 -O1 -mips1, ido-5.3 -g3 -O1 -mips1
evidence: verified
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:

Ten functions of an N64 racing game, all `-g3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`;
all ten matched under ido-7.1 or ido-5.3. Three compiler facts decided rows that no spelling of the statements moved.

1. **Pool doubles as externs change ugen's register cache (ido-7.1 and 5.3 alike).** A 294-instruction probe function
   stores a field into a global and then copies that global into a `Vec3`:
   `D_8010A28C = arg0->f2C; gProbePos.x = D_8010A288; gProbePos.y = D_8010A28C;`. The target keeps the loaded value in its
   register (`swc1 $f4, D_8010A28C; swc1 $f6, .x; swc1 $f4, .y`); every order, chain and type of those lines reloaded
   `D_8010A28C` (475-951). The difference was ten lines above: m2c read the multipliers `8.7` and `0.8` as
   `extern f64 D_80092320..68`. -mips1 loads either as two `lwc1` through `$at`, so the instructions are the same, but with
   the externs ugen drops the cached `D_8010A28C`; with the literals it forwards it. Replacing the ten externs by literals:
   490 -> 0, nothing else changed. Small programs reproduce the forwarding: a global stored from a computed value is always
   forwarded; one stored from a field load is forwarded only once the parameter is homed (after a call), and is reloaded
   when the block also reads an extern double. decomp-repair `double_literal_global` would write the literals but declines
   `-mips1`'s `lwc1` pairs (only `ldc1` or a GPR `lw` pair): on the repair list.
2. **`-g3` schedules within a source line.** A 121-instruction record setter interleaves each statement's address
   arithmetic with the next's, but in one place (`p->d = 0;` then `p->a = p->b = p->d;`) the next statement's `sll`
   is hoisted above the store only when both statements are on one line (a macro body): a grid over every grouping of the
   eight lines found 0 only for groupings that join these two (280 -> 0). decomp-repair rule `readback_store_line_join`.
   The same per-line rule explains a do-while whose last three stores came out in the wrong order (270) where the
   `for (i = 0; i < 3; i++)` it was is exact: rule `counted_do_while_step_for` (and its step form,
   `for (n = 0; n < 20; n++, count++, i++)`, 51 -> 0 on a glyph run).
3. **ido-5.3 versus ido-7.1 at -g3 -O1.** Two functions were exact only under 5.3, each by one tell:
   - an initialised local array (`s16 t[3] = {15, 0, 30};`) is copied from .rodata through `$at` by 5.3
     (`lw $at, 0($t7); sw $at, 0($t6); lhu $at, 4($t7)`), through `$t9` by 7.1 (650 under 7.1);
   - an `s16` result returned from a local is `sll $v0; sra $t8, $v0, 16; move $v0, $t8` under 5.3, `sra $v0, $v0, 16` under
     7.1 (405 under 7.1).

Smaller ones from the same run (each exact):
- `x * 60000` and `x * 1000 * 60` expand to different shift chains; the target's ends with the x60 chain on the x1000 result
  (`sll a, b, 4; subu a, a, b; sll a, a, 2`): rule `staged_constant_product_split` (1920 -> 0).
- m2c's `A && ((X = f(), t = X, t == 10) || t == 11)` was `if (A) { X = f(); if (X == 10 || X == 11) ... }` (each half alone
  60 / 100, together 0); m2c's `case K: v = 0x60; goto L;` into a later `else { v = 0x7F; L: *p = v; }` was the store in the
  case (884 -> 0); a jump table's cases m2c folded into `default:` had their own identical arm (800 -> 0). On the repair list.
- Frames with untouched words (0x40 with 0x34 and 0x20 unused; 0x38 with 12 bytes above the locals) matched only with
  unused locals declared there.

Failed experiments that would otherwise be repeated:
- For (1): `register` locals (move to `$f20`, frame grows), typed struct for the argument, the global `static` or in a
  struct, chained assignments in both orders: all still reload.
- For (2): `(u8)0`, `'\0'`, `(arg0 + arg1)->`, a separate `u8` field for the zero: all 280 (invariant).

What is controlled evidence and what is one function:
- (1) controlled: small programs under both compilers show the forwarding rules; the extern-to-literal swap is one function.
- (2) one function each, plus the line grid (128 groupings, judged).
- (3) one function each; the `$at` copy and the `move $v0` were the only differing rows.
