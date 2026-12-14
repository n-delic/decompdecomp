---
title: Vector add then scale: read the stored field back (SN 2.8.1 mov.d copy)
kind: function
compiler: sn-n64-281 -G0 -mips3 -O2
evidence: verified
date: 2026-12-14
---

What the function (or case) looked like and the exact compiler and flags:

A 64-instruction N64 bowling-game helper: three `f64` vectors added field by field into a destination record, the
first vector then scaled by a double constant, the other two normalised by a call. The target's scale reads
`mov.d $f8, $f0; mul.d $f8, $f8, $f6` after each sum's `sdc1`: a register copy of the stored sum, then an in-place
multiply. The project profile was KMC GCC 2.7.2 (`-G0 -mips3 -mgp32 -mfp32 -O2`); the function is SN GCC 2.8.1
(`sn-n64-281`, `-G0 -mips3 -O2`).

The source change, and the measured result before and after (scores, the judge used):

- The saved best (m2c temporaries: `F(c,0) = t0; ... F(c,0) = t0 * K;`, a search's label, `if (0) goto` and a
  `do { do { } while (0); } while (0);` fence around the third scale): 595 under KMC, 1175 under SN 2.8.1.
- Reading the stored field back (`F(c,0) = F(c,0) * K;`, i.e. `c->a.x *= K`): 60 under SN 2.8.1; the remaining two
  rows were the fenced third multiply scheduled below the stores.
- Plus the fence opened: 0 under SN 2.8.1 (fast_judge, then the app's `compiler_experiments` trial applied with
  `suggest(trial_id)`). A typed `struct { V3 a, b, c; }` with `arg2->a.x *= K`-style statements is also exact there.
- Under KMC 2.7.2 no spelling gives the copy: the read-back is a reload (`ldc1 $f8, ($s0)`, 1075), so the `mov.d`
  copy is the compiler's fingerprint (cse forwarding the stored register into a pseudo of its own).
- decomp-repair `stored_field_reread` now offers the overwrite read-back, once per temporary, all together, and all
  together with `scaffold_strip::unfence` (the last child scores 0 from the exact saved best).

Failed experiments that would otherwise be repeated:

- Locals for the products (`x = s; x *= K;` then stores): 655 (KMC), 265 (SN).
- A `V3 *p` cursor with `p->x *= K` under KMC: 1075. Every library family on the saved best under KMC: no child below 595.

What is controlled evidence and what is one function:

One function; the SN/KMC difference for the read-back (copy vs reload) was measured on the same source under both
profiles.
