---
title: a third dead bit16 test keeps the first null test of a handle resolve from threading past the block
kind: function
compiler: old_agbcc -mthumb-interwork -O2
evidence: verified
date: 2026-12-24
---

A 193-instruction GBA sprite synchroniser. The target reads `ldr r1, [r0]; cmp r1, #0; beq; ldr r0, =BASE; adds r2, r1, #0;
ldr r0, [r0]; cmp r2, #0; beq; ldrh r2, [r2]; adds r2, r2, r0; cmp r2, #0; beq`: the first `beq` lands on the second
`cmp`, and `p` is a copy of the handle.

Source: one pointer local, `bank = &base_global; p = (T *)o->link; do { base = *bank; } while (0);`, then dead
`if ((u16)(u32)p & 0x10000) p = 0;` before the inner `if (p)`, after the `ldrh`, and a third one after the whole resolve,
before `if (p && p->kind == 4)`. All three are always false and compile to nothing.

Measured (app judge and fast_judge): handle resolve in a returning inline, 1320; with the two inner tests, 720; base
address in a local before the handle copy, 230; resolve written into `p` itself, 10; third dead test, 0. The third
test is what makes the first `beq` stop at the second `cmp` instead of jumping to the end.

Failed experiments that would otherwise be repeated: `do {} while (0)` around the resolve or around the inner `if`
(920), returning inline functions (230, the copy `adds r2, r1` is lost), `prove_chain --families all` from the 230 state
(no child improves).

One function; the three-test spelling has no controlled undo test beyond this one.
