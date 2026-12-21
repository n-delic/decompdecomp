---
title: IDO -O1: the parameter tests as one early return, the global test kept as the if, and the reload read narrow
kind: function
compiler: IDO 5.3 -O1 -mips1 -G 0
evidence: verified
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:

A 210-instruction N64 sorter, `void f(s32 arg0)`, IDO 5.3 `-O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul`
(no uopt: every variable lives in its stack home; `arg0` is stored at `0x38($sp)` and read as a byte at `0x3b($sp)`).
Its whole body was one guarded block, `(u8) arg0 != 0 && (u8) arg0 < 0xC9 && G != NULL`, a first call
`g(G, 0, arg0 - 1, 0)` and three runs of a grouping loop. The target reads the byte once for both parameter tests
(`lbu $t6, 0x3b($sp); beqz $t6; slti $at, $t6, 0xc9`), loads `G` for its test and passes that register on
(`move $a0, $t7`), but reloads the byte for the call's argument (`lbu $a2, 0x3b($sp)`, `addiu $a2, $a2, -1` in the
`jal`'s delay slot).

Rule (hypothesis from IDO's output; IDO has no source), as in
`ido-o1-guard-returns-reload-parameter.md`: ugen at `-O1` remembers which register holds a value until a store, a call or
a label; a conditional branch's fall-through keeps it, and `if (c) return;` leaves a label after its jump. So the place of
the reload says where the guard ended: after the parameter tests and before the global's test, which stayed the `if`
around the body.

The source change, and the measured result before and after (scores, the judge used):

The saved best (200, one row: `lw $a2, 0x38($sp)` for the target's `lbu $a2, 0x3b($sp)`) had imitated the reload with
`*&arg0 - 1`. The match (fast_judge, then the app's `compile_and_diff`, 200 -> 0):

```c
    if ((u8) arg0 == 0 || (u8) arg0 >= 0xC9) return;
    if (G != NULL) {
        g((s32) G, 0, (u8) arg0 - 1, 0);
        ...
```

`if (!((u8) arg0 != 0 && (u8) arg0 < 0xC9)) return;` is the same 0.

Failed experiments that would otherwise be repeated:

Each part on the saved best (fast_judge): `(u8) arg0 - 1` alone 495 (the call reuses `$t6` from the first test, and
`addiu $a2, $t6, -1` moves before the `jal`); the two-test guard with `*&arg0 - 1` kept 200. Every test its own guard
(`ido_guard_return_split`'s shape) 1015 with `(u8) arg0 - 1` and 1215 with `*&arg0`: the second test reloads the byte.
All three tests in one guard 300: the body reloads `G` (`lui $a0; lw $a0`) where the target moves `$t7`. Earlier agents'
spellings of the argument, all on the one-`if` form: `(arg0 & 0xFF) - 1` 965, `(s16)(u8) arg0 - 1` 965,
`((u8 *)&arg0)[3] - 1` and `*(u8 *)&arg0 - 1` 745 (`addiu $t8, $sp, 0x38; lbu`), `(u8)(arg0 - 1)` 200, a `u8` parameter
495, `u8` locals 644 to 1763 (they grow the frame).

What is controlled evidence and what is one function:

One function, verified by the app's judge. The decomposition above is controlled (each part undone from the match).
decomp-repair `ido_guard_prefix_return` offers the guard on each leading run of tests (and all of them in one guard),
and `ido_guard_prefix_return_narrow` the same with every `*&v` read as the narrow cast the function applies to `v`
elsewhere; from the saved best its narrow child is the match.
