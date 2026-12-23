---
title: A sum's + 1 in another register: the sum was held in the finished loop counter (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags:

A 234-instruction N64 track-position resolver (KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2`, the function's own
profile, unchanged), recursive: it records the slot in a visited table and returns 0 if an earlier depth saw it (a
`for (i = 0; i < depth; i++)` search), then either maps the offset into the slot's point range in line (two arms with a
`mult`/`div` each, the second wrapping round the lap) and recurses on the slot's next byte, or walks the slot chain out
of line through three calls with frame outputs. The saved best was m2c's goto draft, 11819.

The source change, and the measured result before and after (scores, the judge used):

Scores from the app's judge-worker (`fast_judge.py`), the last confirmed with `compile_and_diff` (byte-identical).

| step | score |
| :-- | --: |
| m2c's saved best | 11819 |
| typed rewrite from the target, the calls' arm first as m2c had it | 12055 |
| the equal-bytes arm written first, `if (e[0] == e[4]) { ... }` (the calls out of line, `bnel` to them); pointer locals for the two globals the target addresses through `$t2`/`$a1` | 495 |
| the slot byte read again into a local of its own instead of reusing the offset's local (`local_web_split`) | 90 |
| both compares written larger-first, `lastLen > lastLen2` and `end > start` (`relational_operand_mirror`) | 50 |
| the wrapped arm's `(count - start) + (end - T)` held in the search loop's finished counter: `i = ...; v = start + (offset * (i + 1)) / n;` | 0 |

The last rows were one register pair: the target keeps the sum in `$v1` and computes `sum + 1` into `$v0`, ours tied
both to `$v1`. local-alloc ties an insn's output to a block-local operand that dies there; a user variable live across
blocks is a global pseudo and is never tied, and the counter `i` already sits in `$v1`, so global.c gives it `$v1` again
(explain_regs: pseudo 86, `for (i = 0; ...)`, prefers `$v1`). The flag test copies the `u8` parameter as the matched
siblings do (`flagByte = flag; if (((u32) next >> 31) | (flagSet = (flagByte != 0))) ...`): `(x >> 31) | (flag != 0)`
on the parameter itself is a `||` with a second branch.

Failed experiments that would otherwise be repeated:
- A fresh local for the wrapped sum used only there (50: block-local, tied again).
- One `len` local for both arms' spans, `len = end - start;` and `len = (count - start) + (end - T);` (10): global, but
  its copy preference from the first arm wins `$v0`. Other dead locals (`next`, `d`, `e`, the flag word, `v`) for the
  sum: 10 to 95; only the counter gives `$v1`.
- The `+ 1` regrouped (`(A + B) + 1`, `1 + A + B`, `(A + 1) + B`, `B + A + 1`): 50 or worse; `start`/`end` as `s32` or
  their reads in the other order: no change.

What is controlled evidence and what is one function:

One function. The tie rule (local-alloc ties only block-local pseudos) is GCC 2.7.2's `local-alloc.c` behaviour and
explains why a fresh block-local is not enough; the choice of the dead counter over other dead locals is measured
here, not traced. decomp-repair `dead_local_stage` stages a top-level `x = (A) + B;` operand into dead locals but not a
nested `(A) + (B)` of an inner `+ 1`: repair request 1797990745-8854.
