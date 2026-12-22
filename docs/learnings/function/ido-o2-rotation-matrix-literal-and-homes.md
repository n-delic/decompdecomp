---
title: IDO -O2, a frame 8 bytes too large - the f64 local that holds a literal is not a local, and one stepped pointer read twice
kind: function
compiler: ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-22
---

A 116-instruction N64 rotation-matrix builder: it reads three angles through a pointer, calls a sine and a cosine on each
(`neg.s; cvt.d.s; mul.d; cvt.s.d`, the degrees-to-radians double held in `$f20`), writes the nine products and copies six
more floats. The project's profile was `-O1 -mips1`, where the saved best stood at 12751; `sdc1 $f20` in the prologue and
filled `jal` slots say `-O2 -mips2`.

**Fix (the isolated judge under `-O2 -mips2`, from m2c's draft):**

| step | score |
|---|---|
| m2c's draft | 3374 |
| its four pointers (`q = arg + 0x10; a = q + 4; b = a + 4; c = b + 0x18;`) as one pointer stepped in place, each element read twice before the step | 499 |
| `*(m + 0x3C) = 1.0f;` moved below the last copied float (`statement_slide`) | 44 |
| the three products m2c holds in locals written where they are read (`m2c_value_temporaries_readback`) | 10 |
| `t = 0.017453293;` for the global that holds the constant (`double_literal_global`) | 10 |
| the `f64 t` local dropped, the literal at its six reads | 8 |
| declarations in home order, the unnamed locals in the holes between the `spXX` ones (`ido_sp_declaration_order`) | 0 |

- **The double.** uopt keeps a repeated double literal in one saved register, loaded before the first call, so with and
  without the local the code is the same. The local still has a frame home at `-O2`, 8 bytes nothing uses. Naming the
  global at each read instead is 3202: it is reloaded after every call.
- **The literal's digits.** `3f91df46aa91ed06` is `0.017453293`, not pi/180 to full precision; the longer literal scores 1,
  with only the pool bytes wrong. Take the shortest decimal that gives the ROM's bytes.
- **The pointer's `spXX` name is not a home.** m2c's `sp30` is the compiler's own spill of the pointer over the first call.
  Declared as `sp30`, below the others, it leaves a hole above and the order repair stays at 8; under a plain name it fills
  one of the holes and the same repair is exact. The holes at 0x4C, 0x44 and 0x40 take the three register locals in any order.

**Did not help:** the declarations in home order with the `f64` local kept (8 -> 13).

decomp-repair rules `m2c_twice_read_steps_one_cursor` and `double_literal_local_inline` (its PR #4462) make the second and the
sixth step. Asked for on the repair list: `ido_sp_declaration_order` on comma-declared lists (it returns nothing for them), and
`double_literal_global` offering the child without the local, since its literal alone ties the score.

One function. That a register-allocated `f64` keeps its home is measured by the judge's offsets, not read in IDO's source.
