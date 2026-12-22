---
title: A callee's two float outputs as scalar locals, so their stores sink past struct member reads (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: controlled
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 160-instruction float leaf-ish routine of an N64 racing game (gcc-2.7.2-kmc `-G0 -mips3 -mgp32 -mfp32 -O2`): it
computes a value from its float stack parameters, calls a helper that writes two floats through `&x, &z`
(`addiu $v0, $sp, 0x30; sw $v0, 0x14($sp); addiu $v0, $sp, 0x34; ... sw $v0, 0x18($sp)`), scales both by members
of a record reached through its first parameter, copies them into a vector and passes it to a matrix multiply. The
target reads the record pointer twice (`lw $v0, 0($s0)` before each `lwc1 0x70($v0)` / `lwc1 0x6C($v0)`) but puts
all four stores (`swc1 0x34($sp)`, `0x28`, `0x30`, `0x20`) after both products, just before the `jal`. The saved best
(2505, m2c) had the outputs as `f32 sp30[2]`, raw `M2C_FIELD` reads, and a wrong callee prototype.

The source change, and the measured result before and after (scores, the judge used):

Rewritten from the target, then each edit reverted alone from the exact source (`fast_judge.py`, the app's judge
worker; the match confirmed with `compile_and_diff`):

- callee prototype `(f32, void *, f32, s32, ...)` with `(arg8, arg0, ...)` -> `(void *, void *, f32, f32, ...)` with
  `(arg0, arg1, ...)`: m2c took a float the caller had loaded into `$f12` at entry as a leading argument; the target
  sets `$a0` and leaves `$a1` (the caller's arg1) alone. Reverted alone: 65 (540 with `arg4` reinterpreted too).
- the two outputs as scalar locals `f32 x, z;` passed `&x, &z`, not `f32 o[2]` passed `o, &o[1]`: reverted 281.
- the record reads as struct members (`arg0->inner->x70`), not raw `*(f32 *)(*(u8 **)arg0 + 0x70)`: reverted 60.
- the tail as `z *= arg0->inner->x70; x *= arg0->inner->x6C; v[2] = z; v[0] = x;`, not m2c's temporaries
  (`a = z * ...; b = x * ...; z = a; v[2] = a; ...`): reverted 100.
- `if (a > 0.0f && b > 0.0f) { base = ...; } else { base = 0.0f; }`, not `base = 0.0f; if (...) base = ...;` (555;
  the default first lets cse share the `0.0f` register with the later `y < 0.0f` test, which the target loads again).

Why (gcc-2.7.2 source, `cse.c` and `sched.c`): any store makes cse drop every memory entry with a varying address
(`invalidate_memory`: `cse_rtx_addr_varies_p`), so the second `*arg0` is loaded again after the store to `z`. The
scheduler is laxer: `true_dependence` treats a load and a store as independent when one is `MEM_IN_STRUCT_P` with a
varying address and the other is neither (a scalar at a fixed frame address). A scalar local's slot is that; an array
element is `MEM_IN_STRUCT_P`, and a raw `*(f32 *)(p + K)` read is not, so with either the stores stay between the
loads.

Failed experiments that would otherwise be repeated:

- `&&` alone (default still before the `if`): 555, the same as m2c's `&` of two flags.
- `v[2] = z = z * ...;` chained: 201; `z *= ...; v[2] = z; x *= ...; v[0] = x;`: 201.
- the `goto` into the shared arm (m2c's `block_15`) and the arm written twice compile identically.

What is controlled evidence and what is one function:

Each row above is a single revert from the exact source (controlled for this function). The library reaches 0
from each revert by itself (`default_expression_into_else`, `local_array_scalars`, `stored_global_readback`,
`field_struct_view` from m2c's `M2C_FIELD` spelling) except the prototype one, now decomp-repair rule
`leading_stale_f12_argument_drop` (#4340). m2c also wrote the helper call in both arms of the clamp (`f(.., 0.0f, ..)`
and `f(.., v, ..)`) where the target has one `jal` after the join: `v = 0.0f;` written first in that arm (the target's
`mov.s` comes before the arm's store) and the call once after the `if`, 2810 -> 1985 on the stripped draft; written
last in the arm it was 2440, and 525 against 70 near the match (rule `arm_calls_merged_after_if`, #4342, #4343). The
saved best also kept the search's `void *__repair_hdr_arg0 = arg0;` alias, whose extra pseudo lost the target's
`move $a0, $s0`: dropping it was 1180 -> 625 on a stalled chain state (rule `repair_hdr_alias_drop`, #4345).
With the three rules applied to m2c's stripped draft (2810 -> 1310), `prove_chain.py --families all --max-judged 0`
goes 1310 -> 60 (`else_single_arm_swap`, `default_expression_into_else`, `store_value_before_stores`,
`same_line_store_reverse`) and stalls on the two store rows; `--combine 8` over the scalar-split and record-view
families then merges two children to 0: the outputs as scalars and the member reads only pay off together.
The cse/sched rule is read from the source; it is one function's evidence for it.
