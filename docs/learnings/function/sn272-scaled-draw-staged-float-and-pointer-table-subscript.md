---
title: An int scaled in a call-saved float register is a reused f32 local, and a pointer table read passes a global's store only as a subscript (1035 -> 0)
kind: function
compiler: SN GCC 2.7.2 (sn-n64-272-0006) -G0 -mips3 -O2 -mgas
evidence: verified
date: 2026-12-21
---

What the function looked like: a 117-instruction N64 draw routine. It takes a matrix from a pool, works out a scale from
a frame number, builds and multiplies matrices, and appends three display-list commands. The saved best was 1035 under
build 0004, and that build cannot reach it: the matching C scores 770 there and 0 under 0006.

Two rows name the source:

```
mtc1 $v0,$f20; cvt.s.w $f20,$f20; mul.s $f20,$f20,$f0; trunc.w.s $f0,$f20
```

`$f20` is call-saved and holds the scale later in the function, so the conversion was worked out in that same local:
`f = g; f *= K; n = f;`. The expression `n = g * K;` takes a scratch register. It has to be the local, not the
parameter that also dies there: reusing the `f32` parameter loads it before the narrow stack parameter (120).

```
sw $a0,%lo(CUR)($a1); sw $a2,%lo(CUR)($a1); lw $v1,0($v0)
```

The table entry is loaded above the cursor's stores. GCC 2.7.2 lets a load pass a store to a scalar global when the load
is part of an aggregate at a varying address. A subscript is marked so; m2c's cast sum is not.

Scores under 0006, each edit taken out of the finished source or put in as the last step:

| edit | without it |
|---|---|
| `f = g; f *= K; n = f;` in the reused local | 350 |
| one multiply for the staged form, `f = g * K; n = f;` | 20 |
| `scale = p * 0.75f` before the flag test, as the target has it | 1675 |
| float literals instead of named pool words | 215 |
| table read as `T[i * 2]`, `T[i][0]` or `T[i].p`, not `**(s32 **)((i * 8) + (s8 *) &T)` | 180 |
| parameters used directly, no `f_x = arg1` copies | 240 |
| commands each through their own `CUR++` record | 840 |

A cast on the symbol is enough for the table: `((s32 **) &T)[i * 2]` and `(*(s32 *(*)[]) &T)[i * 2]` are exact, but a row
view (`((s32 *(*)[2]) &T)[i][0]`) stays at 180.

What is controlled evidence and what is one function: the tables are one function under one compiler. The scheduling
reason was read from the order of the rows, not from a compiler dump. decomp-repair `pointer_table_subscript` and
`scaled_int_staged_in_float_local` make the two edits; with them the untouched m2c draft reaches 0 through library
families alone (`global_command_run`, `float_literal_global`, `scratch_merge`, `stack_local_size_adjust`), so the saved
best, a wrong program with one command word written twice, was the harder start.
