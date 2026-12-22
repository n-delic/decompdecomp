---
title: A global reloaded right after its decrement is a volatile written --G
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

A 43-instruction N64 loop over 25 twelve-byte load slots decrements a byte global when a flag is set and then calls a
release function. The target stores the decremented byte and loads it again at once into a register nothing reads:
`lbu $v0, %lo(G)($v0); addiu $v0, $v0, -1; lui $at, %hi(G); sb $v0, %lo(G)($at); lui $v0, %hi(G); lbu $v0, %lo(G)($v0)`.
The m2c draft (`extern u8 G; ... G -= 1;`) had every other instruction right and scored 200: the two missing rows.

The source was `extern volatile u8 G; ... --G;` (`G--;` too): 200 -> 0 in the app's isolated judge and confirmed
matched by the app. GCC 2.7.2 reads a volatile back after a pre- or post-increment, whose value is the variable's new
value, even when the statement discards it; it does not after a compound assignment.

Failed experiments, all with the same flags: the volatile declaration alone with `G -= 1;` or `G = G - 1;`: 200 (no
reload); a reload statement `G -= 1; G;` on a plain global: 200; a volatile cast on the step
(`--*(volatile u8 *)&G;`, also through `__typeof__`): 1251 (the address goes into a register as well);
`*(volatile __typeof__(G) *)&G -= 1;`: 1171; `(void)(G -= 1);` with the volatile declaration: 200.

Controlled: the six spellings were judged on the same function with one judge, so the `--`/`-=` difference under a
volatile declaration is a compiler fact here; that it holds for other widths and for `++` is inferred, not measured.
Only one function. decomp-repair rule `extern_step_volatile_readback` (#4113) offers both edits as one child, guarded on
the store-then-reload in the target's listing; the pinned v0.6.716 and main before #4113 had neither edit (prove_chain:
344 children, none better than 200).
