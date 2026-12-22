---
title: A float clamp's bc1f with the store in its slot: the value stored first and a double literal compared (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 36-instruction N64 ratio clamp in a racing game, KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2` (the project's profile,
unchanged): one word table picks 1.0f, otherwise a float quotient of two table reads, clamped to 2.0, stored through the
pointer parameter and copied to a global. The target's clamp:

```
div.s $ft0, $ft0, $fv0
lui $at, %hi(D_800D2400)
ldc1 $fv1, %lo(D_800D2400)($at)     # 2.0 as a double
cvt.d.s $fv0, $ft0
c.lt.d $fv1, $fv0
nop
nop
bc1f .L_join
swc1 $ft0, 0x0($a0)                 # the quotient, stored on both paths
lui $at, 0x4000
mtc1 $at, $fv0
nop
swc1 $fv0, 0x0($a0)
```

The matching C:

```c
        t = num / den;
        *arg0 = t;
        if (t > 2.0) {
            *arg0 = 2.0f;
        }
```

The source change, and the measured result before and after (scores, the judge used):

The app's judge (`fast_judge.py`; the 0 confirmed by `compile_and_diff`), scoring version 2:

| source | score |
|---|---|
| saved best: `if (D_800D2400 < (f64) t) { *arg0 = 2.0f; } else { *arg0 = t; }`, `extern f64 D_800D2400;` | 210 |
| the extern written as the literal `2.0` (`double_literal_global`) | 210 |
| `*arg0 = t; if (D_800D2400 < t) *arg0 = 2.0f;` (extern kept) | 280 |
| `*arg0 = t; if (t > 2.0) *arg0 = 2.0f;` (both) | **0** |

Why, from the compiler's source (gcc-2.7.2 reconstruction: `reorg.c`, `flow.c`, `sched.c`):
- With the store in the `else` arm, reorg can only steal it into an annulled slot: `fill_slots_from_thread` takes an insn
  non-annulled only if it `! may_trap_p`, and a store through a pointer may trap. So the branch is `bc1fl` (210).
- Written before the test, the store is an ordinary insn before the branch that `fill_simple_delay_slots` moves into the
  `bc1f`'s slot, but only past insns that don't read memory. A load of the extern double is a memory read after a store,
  so the store stays above it. sched1 (which runs before register allocation) then schedules the low-priority store first,
  the quotient dies at `cvt.d.s`, and local-alloc ties it to the conversion's `$f0` (280).
- The literal `2.0` is a constant-pool load (unchanging memory), which a store doesn't conflict with. The store reaches the
  slot, the quotient lives past `cvt.d.s` and keeps `$f4` (0). `D_800D2400` holding `40 00 00 00 00 00 00 00` was the clue.

decomp-repair rule `else_value_store_default` (#4121) writes the store-first form; with `double_literal_global` it reaches
0 from the saved best (`prove_chain --families double_literal_global,else_value_store_default --combine 8`). The
whole-library `--combine 8` doesn't pair them, because the rule's child alone (280) ranks below the composer's best 8.
That gap is on the repair list.

Failed experiments that would otherwise be repeated:

- Store-first with the extern kept, every spelling: `*arg0 = t; if (t > D)`, read-back `if (D < *arg0)`, `t /= den` in
  place, a `f64 d = t;` copy before the store, `t` assigned in both outer arms (a global pseudo), a `goto` join: 275-280.
  The store is held behind the extern's load in each.
- A store in both inner arms (`if (c) { *arg0 = t; *arg0 = 2.0f; } else *arg0 = t;`): 210. flow.c deletes the first of
  two stores to one address with no memory read between them (`last_mem_set`), so reorg never sees it at the head of
  both threads.
- Store first plus a redundant `else { *arg0 = t; }`: 130 with the extern (the quotient keeps `$f4` but the store stays
  above the `ldc1`), 10 with the literal.
- `*arg0 = c ? 2.0f : t;` (210), `if (!(D < t)) *arg0 = t; else *arg0 = 2.0f;` (310).
- `prove_chain --families all` from the saved best (162 children) and from the literal form (159): nothing below 210.

What is controlled evidence and what is one function:

One function. The store-first and literal edits were measured alone and together on it. The compiler reasons come from
reading the reconstructed 2.7.2 source and the `-da` dumps (`passes.py`: flow's deleted store, sched1's order). They
haven't been checked on a second function.
