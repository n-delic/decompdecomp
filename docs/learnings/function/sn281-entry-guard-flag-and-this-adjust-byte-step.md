---
title: Entry guard held in a flag gives slti/xori/beqz; a virtual call's this-adjustment is a byte step (SN 2.8.1)
kind: function
compiler: sn-n64-281 -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64
evidence: verified
date: 2026-12-14
---
What the function looked like: a 36-instruction N64 predicate (`s32 f(void)`, SN GCC 2.8.1 `-G0 -mips3 -O2 -mgas -meb
-mcpu=VR4300 -mhard-float -mfp64`): if a global counter is below 6 it returns 0, otherwise it makes two C++ virtual
calls through objects reached from a global pointer table (vtable entry: an `s16` this-adjustment at +0x40 and the
method at +0x44) and returns whether the `s16` at +4 of both results is equal. The target opens with
`slti; xori; beqz` and adds the adjustment with a bare `addu`.

The source change (app judge, fast_judge with the same worker; saved best 500):
- m2c typed the object pointer `void **` and wrote `temp_v0 + adjustment`, which C scales (`sll $a0,$a0,2`, twice).
  Written as a byte step, `(s8 *)temp_v0 + adjustment`, both shifts go: 500 -> 300.
- The entry guard `if (G < 6) { return 0; }` compiles to `slti; bnez`. Holding its value in a flag first,
  `s32 ok = G >= 6; if (!ok) { return 0; }`, gives the target's `slti; xori; beqz` and its block order: 500 -> 200.
  (Hypothesis, not traced in the compiler: the `>=` is computed into a pseudo as `slti; xori` and the `if` tests it.)
- Both together: 0 (matched in the app, revision 86061faa5e).
The decomp-repair family `virtual_call_guard_flag` offers each step and both in one child; its combined child from
the exact saved best judges 0.

Failed experiments: `if (G >= 6) { ...; return x; } return 0;` (370, the right compare but `beqz` to a `j` stub),
`if ((G < 6) == 0)` and `(G >= 6) != 0` (370: folded back), a `static` inline predicate (960), a `volatile` flag
(869), `(u32)G >= 6` (570), the whole function as one `&&` return (1335), a result local set to 0 first (230),
keeping the first call's result as `s16` (an extra `sll/sra` pair).

Controlled evidence: one function. The prove_chain run over all pinned families from the saved best found no child
that improved on 500.
