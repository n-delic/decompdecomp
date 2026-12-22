---
title: IDO -O1 hidden result pointers are record-returning calls, and register locals take frame homes in declaration order
kind: function
compiler: IDO 5.3 -O1 -mips1 -G 0
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 174-instruction N64 piece-panel initialiser, IDO 5.3 `-O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul`. The
saved best was 1458 with a 0x70 frame (target 0x68). Two callees take `$sp + K` in `$a0`, their results are never read from
`$v0`, and their matched C ends `*(H4 *)arg0 = v; return arg0;`: that is what a function returning a record compiles to.

The source change, and the measured result before and after (scores, the judge used):

Measured with `fast_judge.py` on the saved best, and as the last edit with all the others made; the final source was also
confirmed with the app's `compile_and_diff` (0).

| edit | alone (from 1458) | without it |
|---|---|---|
| `f((U4 *)&sp60, x)` as `sp60 = f(x)`, and `f((U4 *)&sp3C, x); g((U4 *)&sp40, x); h(.., *(U4 *)&sp3C, *(U4 *)&sp40, ..)` as `h(.., f(x), g(x), ..)` | 1468 | 34 |
| a callee returns `u16`: `k(x) & 0xFFFF` as an argument loses its mask (`andi $s4, $v0, 0xFFFF` in one instruction) | 933 | 561 |
| `s32 sp54[3]; *(T *)&sp54 = *(T *)p` as a local record of bytes, `sp54 = *(T *)p` (`lwl/lwr` loads, `sw` stores) | 588 | 900 |
| the field copy `p->6 = p->8` before `p->0 = 1` instead of after it | 1438 | 20 |
| the register pointer declared first and the narrow register locals after every stack local | 1515 | 23 |
| m2c's never-read `s32 sp48; s32 sp44;` dropped | 1506 | 28 |
| the `struct { u8 v; }` parameter wrapper back to a plain `u8` (`lbu 0x6B($sp)`, the word's low byte) | 1458 | 8 |

A register that holds a nested call's result (`$s4` here) is not a declared local: it comes after the declared ones.

decomp-repair #4152 has the last six as rules (`masked_call_argument_u16_return`, `unaligned_words_record_local`,
`field_copy_before_constant_store`, `register_locals_below_stack_locals`, `unread_stack_scalars_drop`,
`byte_record_parameter_plain`). The first needs a prototype linked to its calls and is on the repair list.

Failed experiments that would otherwise be repeated:

- Byte-aligning the copied record's type but keeping `s32 sp54[3]` with a cast on the left: 1473, worse than 1458, since a
  cast address is stored with `swl/swr`; the local itself must be the record.
- A `(u16)` cast on the word-returning call instead of a `u16` prototype: 206 where the prototype is 0.
- Dropping the unread scalars first (earlier agents, several times): 1506, because the locals above were not in order.
- `u16` members for a pair assigned from `(s16)` casts add `sll/sra`; `s16` members or no casts.

What is controlled evidence and what is one function:

The table is one-edit-at-a-time measurement on one function. Why the declaration order sets the homes is known from
earlier entries; why the copy's load takes the lower temporary only when it comes first is observed, not traced.
