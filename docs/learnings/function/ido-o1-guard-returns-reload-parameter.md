---
title: IDO -O1 guard clauses reload the parameter where a volatile parameter only imitated it
kind: function
compiler: IDO 5.3 -O1 -mips1 -G 0
evidence: verified
date: 2026-12-18
---

What the function (or case) looked like and the exact compiler and flags:

A 132-instruction N64 game-state handler, `void f(void *arg0)`, IDO 5.3 `-O1 -mips1 -G 0 -non_shared -Xcpluscomm
-Wab,-r4300_mul` (no uopt: every variable lives in its stack home). Its whole body is one guarded block:
`arg0->p != &A && (arg0->p->flags & 0x10) == 0x10`, then a byte-table loop, an `if (arg0->p == &B) arg0->p->b = 0xE;`,
calls and stores. The target reloads `arg0` and `arg0->p` for the second test (`lw $t9, 0x20($sp); lw $t0, 8($t9)`),
but keeps `arg0->p` in `$t1` from the `if (arg0->p == &B)` test into its body (`sb $t4, 0xB($t1)`).

Rule (hypothesis from IDO's output; IDO has no source): ugen at `-O1` remembers which register holds a value it
loaded until a store, a call or a label. A conditional branch's fall-through keeps that memory, so the second operand
of `&&` and the body of an `if` reuse the loads. `if (c) return;` leaves a label after its jump (later folded into one
`beq` to the epilogue), so the next statement reloads everything.

The source change, and the measured result before and after (scores, the judge used):

The saved best (100, one extra `sw $t0, 0x18($sp)`) had reproduced the second test's reloads with
`void * volatile arg0` and a `(u8 * volatile *)` cast, which then forced the reload in the `if (arg0->p == &B)` body
too, so it read that test through a block-local non-volatile copy, `void *nvarg0 = arg0;`, whose store is the extra
row. The match (fast_judge and the app's `compile_and_diff`, 100 -> 0):

```c
void f(void *arg0) {
    if (*(u32 **)((u8 *)arg0 + 8) == &A) { return; }
    if (((*(u8 **)((u8 *)arg0 + 8))[0xB] & 0x10) != 0x10) { return; }
    ...
    if (*(u8 **)((u8 *)arg0 + 8) == B) { (*(u8 **)((u8 *)arg0 + 8))[0xB] = 0xE; }
```

Each part measured on the saved best (fast_judge): guard split alone 100; volatile dropped alone 1015; copy inlined
alone 470; split + volatile dropped 100; split + copy inlined 470; volatile dropped + copy inlined 915; all three 0.
decomp-repair `ido_guard_return_split` offers the split (`ido_guard_return_split`) and the three together
(`ido_guard_return_split_plain`) as one child; `prove_chain.py --families all` (257 children of the library's
families) found no step from 100 before it.

Failed experiments that would otherwise be repeated:

Earlier agents' 38 trials on the volatile form: `register` copy (554), `register u8 *` field local (602), a plain
`u8 *p = arg0->p` local (205), casting the volatile away with `*(void **)&arg0` (715), no copy (470), a volatile copy
(700). Every form that keeps `volatile` on the parameter leaves either the copy's store or a reload in the body.

What is controlled evidence and what is one function:

One function, verified by the app's judge. The subset scores above are controlled (each edit undone from the exact
source on the same compiler). The ugen rule is inferred from the output, not from compiler source.
