---
title: Record fill: stores in field order and a weighted sum staged (480 -> 0)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-14
---

What the function (or case) looked like and the exact compiler and flags:

A 62-instruction N64 record copy built by KMC GCC 2.7.2 (`-G0 -mips3 -mgp32 -mfp32 -O2`; the saved profile was
right, SN 2.8.1 narrows the `(s8)` of each word field to an `lbu` at `+3` and scores 2668). It `strcpy`s a name from
`src + 0x14` into `dst`, then copies about twenty fields from `src` to `dst`, one of them a weighted sum
`((src->a * 5 + src->b) * 3 + 7) + src->c`, and ends with three halfword constants (`0xCF, 0xCF, 0`). The target keeps
the name pointer in an address-taken local (`sw $a1, 0x10($sp)` in the call's delay slot, frame 0x28).

The source change, and the measured result before and after (scores, the judge used):

The saved best (480 in the app) no longer compiled locally: m2c called `strcpy(temp_a1)` with one argument, and the
callee's matched prototype takes two. Measured with `fast_judge.py` (the app's judge), then confirmed by the app (0):

| step | score |
|---|---|
| `strcpy(arg0, temp_a1)` (the target never writes `$a0`: `passthrough_argument`) | 800 |
| + the search's `do { do { S } while (0); } while (0);` fences opened | 1005 |
| + the stores after the sum in field-offset order (`0x24` before `0x28`, `0x2F` before the `0x54` halfwords) | 265 |
| + 0x24/0x28 alone instead | 800 |
| + both orders, sum unchanged | 205 |
| + the sum staged: `t = a * 5 + b; u = t * 3; do { v = c + (u + 7); } while (0);` | **0** |

Why each part (hypotheses from the dumps, `passes.py`/`explain_regs.py`): with `0x2F` stored after the constants the
destination parameter outranks the source one and the two swap `$s0`/`$s1`; `0x28 = arg2` written before the `0x24`
load-store pair is scheduled a pair too early. In the sum, the target loads `c` after the product into the result's
register and adds it as the first operand (`lw $v1, 0x11c($s0); addu $v1, $v1, $v0`): that needs `c` to be the first
operand of the last add and its load late, which only the staged form gives; the `do { } while (0)` around the last
add is a scheduling boundary that keeps `addiu 7` above the `lw` (60 without it). That fence and `(void)&name` (the
address-taken name local that gives the 0x28 frame and the `sw $a1, 0x10($sp)`) are the scaffolding the match uses.

decomp-repair `field_fill_sum_stage` offers the whole combination as one child from the exact saved best (with
`passthrough_argument`'s call fix), which judges 0.

Failed experiments that would otherwise be repeated:

- Every single-expression spelling of the sum (operand orders, `C + (E)`, ternary, `if`/`else` arms, `u8`/`s32`
  result, `+=` in two statements): 205-640; the load is always scheduled before the product's last `addu`.
- `t = a*5+b; t = t*3+7; v = c + t;` 100 (the product's registers rotate); `prove_chain --families all --combine 8`
  from there found `self_update_local_split + operation_scope_depth` (60), and moving the fence to the last add gave 0.
- `prove_chain --families all` from the plain rewrite: `block_head_fence` + `staged_store_rise` 470, then nothing.

What is controlled evidence and what is one function:

One function, verified byte-identical by the app. The field-order rule is a developer's natural order, not a measured
compiler law.
