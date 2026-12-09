---
title: A transform stored through an f32 view reloads the global, and a forwarded argument wins $s4
kind: function
compiler: sn-n64-281 -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64
evidence: verified
date: 2026-12-09
---

What the function (or case) looked like and the exact compiler and flags:
A 679-instruction N64 actor update in a KSEG0-less overlay (the function's own profile above, unchanged). It caches
the actor's state record in a global pointer, runs the actor's callback from a 0x6C-stride table, ticks three byte
timers, and then transforms a model vertex by the actor's 3x4 matrix in three places (`out = M * v + T`), testing
fields of the global state pointer after each transform. The saved best (m2c, 2535) had a `M2C_UNK (*temp_s0)()`
callback local and `goto block_92` ladders.

The source change, and the measured result before and after (scores, the judge used):
App judge (`setup.py try`) and `fast_judge.py`, which agreed at every step.
1. Clean rewrite from the target's control flow (typed `Actor`/`State` records, `if (!(..)) goto end;` exits,
   `switch` on the 0x1D/0x35 kinds), pool floats as absolute reads: 2535 -> 1145.
2. A pointer local of its own for the tail (`p = G; if (p->m44 & 4) goto end; .. if (p->mDC) f(p);` in both arms,
   which the target shares at one label with the pointer in `$a0`); the same name as the entry's state local
   lengthened it and moved the prologue: 1145 -> 365.
3. The transform written through `f32 *o = a->out; o[0] = ..; o[1] = ..; o[2] = ..;` (a helper macro's output
   pointer): the target reloads the global state pointer after the stores (`lw $v0, %lo(G)($s2)` above the last
   `swc1`). Member stores are MEM_IN_STRUCT_P and never conflict with a scalar global, so cse kept the pointer from
   before the stores; a store through a plain pointer makes cse forget it, and the scheduler still lifts the reload
   above the last store: 365 -> 260. decomp-repair `member_run_pointer_view`.
4. `lw $s2, 0x114($a0); move $v0, $s2; sw $v0, %lo(D_8007AFDC)` is `D_8007AFDC = G->m114; s2 = G->m114;` (the
   second read becomes the copy after reload): 260 -> 210. decomp-repair `published_field_reread`, which never fired
   on this function because the declaration scanner stopped at the function-pointer local (fixed with the family
   above).
5. The last rows were `$s4`/`$s5` exchanged between the parameter (5 refs / 168 live, 0.0595) and the
   `%hi(D_8007AFF8)` pseudo (3 / 50, 0.06). `func_802BB6C4()` is `func_802BB6C4(arg0)`: the callee reads `8($a0)`, and
   the caller's `$a0` still holds the parameter at the call, so the argument costs no instruction (reload_cse drops the
   `move a0, s4`) but adds the reference that ranks the parameter first: 210 -> 0.

Failed experiments that would otherwise be repeated:
- Float literals `110.0f`/`25.0f` for the pool words at 0x002142A4/A8 (ROM 0x1E03E84 through the module's base
  0x1BEFBE0): the running app still says ".rdata+0 where the ROM's code has no address" (1745 vs 1145 with
  `*(f32 *)0x2142A4`). The match uses the absolute reads; the literals are what the game wrote.
- `*&a->out[k] = ..`: folded back to the member by the front end (365). A `char *` view with byte offsets: 380.
  Per-store `__typeof__(..) *q = &..; *q = ..;` or one pointer re-aimed per store: 380.
- `D_8007AFDC = s2 = ..`, casts, `volatile` on the store, a block-local copy: all identical to the plain form.
- Entry statement orders (720 of them), `s16 idx`, nesting the first `if` instead of `goto`: no effect on the
  `$s4`/`$s5` tie; moving `s2 = NULL` into the first block fixed it but moved the prologue.
- `prove_chain` reached 0 from step 4 with `param_copy_label_guard` (`if (arg0 != 0) p = *(State **)arg0;`, a dead
  read that only adds a reference): the forwarded argument is the faithful form of the same priority change.

What is controlled evidence and what is one function:
One function. The alias rule (in-struct stores vs a scalar global) is GCC's `true_dependence`, so step 3 should hold
for any GCC 2.x target that reloads a global pointer after member stores. Step 5 depends on the callee's own
assembly, which no library family can see: a draft that leaves an untouched `$a0` unpassed to a callee that reads
it is a gap for the app's signature checks (`signatures.py`), not yet closed.
