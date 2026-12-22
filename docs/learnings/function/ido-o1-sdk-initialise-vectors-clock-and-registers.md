---
title: IDO -O1, the SDK's initialisation routine is four record copies to literal vectors, a u64 defined in the file, plain call tests and volatile literal registers
kind: function
compiler: ido-5.3 -O1 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-22
families: [vector_record_copies_literal_target, call_truth_test_compare_drop, ido_int64_global_halves_quotient, ido_register_symbol_volatile_literal]
---

What the function (or case) looked like and the exact compiler and flags:

- libultra's initialisation routine in an N64 puzzle game built with IDO 5.3, 176 instructions: status register, two waits on
  the serial bus, a handler stub copied to the four exception vectors, cache and TLB calls, the clock rate scaled by 3/4, the
  video clock per TV type, three audio registers. The project's profile is `-O1 -mips1`; the target uses loaded values at once
  (`lw $t1; ...; bnez $t1` with no `nop`), so it is `-mips2`. The saved best was 5263 under `-mips1` and **5803 under `-mips2`**:
  the right instruction set scores worse until the C is right.

The source change, and the measured result before and after (scores, the judge used):

Written from the SDK's shape with typed records it was at 2145 on the first try and 0 on the second (`fast_judge.py`, then recorded
by the app). The same as edits of the saved best, all under `-mips2`, in the order that improves at every step:

| edit | alone | in this order |
|---|---|---|
| the stub copied through `s8 *p` in a `do { } while (0)` -> four `*(Rec *) 0x80000000 = *(Rec *) &stub;`, the first target the literal address, not `&D_80000000` | 2330 | 2330 |
| `while (f(x) != 0)` -> `while (f(x))`, on both waits | 5803 | 2035 |
| `extern u32 H; extern s32 L;` with `__ll_mul`/`__ull_div` -> `u64 H;` defined in the file, `H = v;`, `H = H * 3 / 4;` | 5120 | 1225 |
| `D_A4500008 = 1;` -> `*(volatile u32 *) 0xA4500008 = 1;`, all three registers | 6233 | **0** |

decomp-repair #4359 has them as JSON rules; run one after another on the saved best they give exactly this chain.

Why each matters:

- The symbol `D_80000000` as a record's target is addressed `lui; addiu`; the literal's `lui` alone is the whole address.
- An `extern` 64-bit global takes a `lui $at` for each half. Defined in the unit, both halves are stored through one.
- The written `!= 0` on a call compiles to the same `bnez $v0`, but every `$tN` after it is one register round (63 register rows, 1515,
  with the other three edits in). Dropping it on one of the two waits changes nothing; both are needed.
- An extern store goes through `$at` and is scheduled into the epilogue; the volatile literal takes a temporary and stays in order.

Failed experiments that would otherwise be repeated:

- `-mips1` with every edit except the plain call tests: 6595. `-O2 -mips2` with the first typed rewrite: 12900.
- The four edits less one: the vectors' literal 5200, the `u64` 2755, its definition 2705, the registers 1540, the call tests 1515
  (each measured with the call tests still to do).
- No effect at all (1515 stays): `void` or `u32` return types on the callees, `u32` for the word read, a declaration initialiser,
  `while` for `if (c) { do { } while (c); }`, the stub declared as a record, `volatile` on the registers dropped.

What is controlled evidence and what is one function:

- One function, verified in the app. The edits were judged one at a time from one saved best; the reasons are inferred from these
  probes, since IDO's source is not public.
