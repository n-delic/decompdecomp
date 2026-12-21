---
title: "IDO -O1: one || guard reloads a narrow parameter where a sign cast imitated it"
kind: function
compiler: IDO 5.3 -O1 -mips1 -G 0
evidence: verified
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:

A 69-instruction N64 text-glyph drawer, `void f(u8 *font, u8 c, s32 a2, ...)` (nine parameters, the last six passed
through to a 12-argument blitter), IDO 5.3 `-O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul` (no uopt: every
variable lives in its stack home). It folds lower case to upper case, then range-checks the glyph and calls the
blitter with offsets read from a byte table. The target reads `c` for both range tests from one load
(`lbu $t8, 0x3f($sp); slti $at, $t8, 0x20; bnez ...; slti $at, $t8, 0x60` in the delay slot), then reloads it
unsigned before the subtraction (`beqz ...; nop; lbu $t9, 0x3f($sp); addiu $t0, $t9, -0x20`).

Rule (hypothesis from IDO's output; IDO has no source), extending
[ido-o1-guard-returns-reload-parameter](ido-o1-guard-returns-reload-parameter.md): ugen at `-O1` keeps a loaded value
across a conditional branch's fall-through and forgets it at a label. `if (A && B) { BODY }` has no label before BODY,
so BODY reuses the test's register; `if (!A || !B) { return; }` has one after the guard's jump, so BODY reloads; and
two guards, `if (!A) return; if (!B) return;`, put a label between the tests too, so B reloads as well.

The source change, and the measured result before and after (scores, the judge used):

The saved best (200, one row: `lb` where the target has `lbu`) had imitated the reload with a sign cast,
`c = (s8) c - 0x20;` inside `if (c >= 0x20 && c < 0x60) { ... }`. The match (fast_judge and the app's
`compile_and_diff`, 200 -> 0):

```c
    if (arg1 < 0x20 || arg1 >= 0x60) {
        return;
    }
    {
        arg1 = arg1 - 0x20;
        func_80059048(...);
    }
```

Each part measured on the saved best (fast_judge): cast dropped alone 685 (no reload at all, every later temporary one
register off); one `||` guard alone 200 (the reload is there, but `lb`); two guards with the cast dropped 505 (an extra
reload between the tests); one guard with the cast dropped 0. Seven other spellings of the subtraction with the `&&`
block (`-=`, `(u8)(c - 0x20)`, `(s32)`, `(u8)`, `(u16)`, `(s16)` casts, `+= -0x20`) all scored 685: the reload comes from
the label, not from the expression. `prove_chain.py --families all` (91 children) found no step from 200: the library's
`ido_guard_return_split` only offered the two-guard form, and nothing dropped the cast together with a guard.
decomp-repair `ido_guard_return_single` (the one guard) and `ido_guard_return_single_recast` (the one guard with every
same-width sign cast of a self-assignment dropped, as one child) in the `ido_guard_return_split` module offer it now.

Failed experiments that would otherwise be repeated:

The two-guard split (505 with the cast dropped, 200 with it kept) and every spelling of the subtraction listed above.

What is controlled evidence and what is one function:

One function, verified by the app's judge. The subset scores are controlled (each edit undone from the exact source on
the same compiler). The ugen rule is inferred from the output, not from compiler source.
