---
title: One sign-extended call does not make the parameter s16; and a goto into a shared tail is the arm's own tail with the staged operand inline
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: controlled
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 74-instruction N64 recursive slot-tree flag setter, `f(slot, mode, flags)`: four modes compared in order 2, 0, 1, 3,
each ORs `flags << 8` (mode 0: `<< 10`) into a slot's flags word; modes 2 and 3 recurse into the child, mode 3 walks the
siblings. The project's KMC GCC 2.7.2 profile, unchanged. The target sign-extends the slot before one callee only
(`sll $a0,$s0,16; jal getSlotFlags; sra $a0,$a0,16`) and uses the raw word everywhere else: `move $s0,$a0` at entry,
`addu $a0,$s0,$zero` for the other three callees, and the child and sibling results straight from `$v0`. m2c typed the
parameter, its loop copy and the child temps `s16` from that one extension, which re-extends at entry and after every
call (saved best 1350).

The source change, and the measured result before and after (scores, the judge used):

The app's standalone judge (`fast_judge.py`), then `compile_and_diff`:

| state | score |
| --- | --- |
| saved best (m2c, `s16` web, `goto` ladder) | 1350 |
| any one of: callee prototypes taking `s32`, the two callees returning `s32`, the parameter `s32` | 1350 |
| the locals `s32` alone | 2675 |
| all four at once | 540 |
| then call_result_one_local, function_local_block_decl, param_copy_local_elim (library) | 220 |
| the `goto block_7` arm given its own tail with the staged shift inline | 0 |
| (that tail copied with the staged local kept) | 310 |

The source the target has is the plain one: `void f(s32 slot, s32 mode, s32 flags)` with an `if / else if` chain, word
locals, `getSlotFlags(s16)`, `setSlotFlags(s32, s32)` and `getSlotChild`/`getSlotSibling` declared to return `s32` in this
unit (their own definitions return `s16`: GCC 2.7.2 re-extends an `s16` result at the caller, the target does not).
Written that way from scratch it was 900 with the `s16` returns and 0 with `s32` ones; the library's
`callee_return_wide` takes 900 -> 300 -> 0 by itself.

So: a single `sll 16; sra 16` before one `jal` is the callee's narrow parameter, not the caller's variable. Read every
other use of the register before typing the web `s16`.

The second step is decomp-repair rule `goto_tail_staged_value_inline` (#4261): m2c's `v = a; v <<= K; goto L;` into
the later arm's `L: f(x, w | v); return;` becomes `f(x, w | (a << K)); return;` in the jumping arm. The tail copy alone
keeps the staged register and is worse; jump2 cross-jumps the copies only after allocation.

Failed experiments that would otherwise be repeated:

- prove_chain from the saved best with no cap: 2009 of 2077 children, none below 1350 (each width edit alone is
  neutral or worse). The widening of the whole web is on the repair list (1797927614-22f3).
- Dropping the `once_0` fence, the `arg1` copy or the `(s16)(v << 16 >> 16)` cast changes nothing at 220.

What is controlled evidence and what is one function:

The width table and the tail step are controlled (one edit set at a time on the same seed, exact judge). That the
original declared the two callees as returning a word in this unit is one function's reading.
