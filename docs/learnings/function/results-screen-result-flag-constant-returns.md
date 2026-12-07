---
title: A results screen's result flag as constant returns, and a ternary argument as one call per arm (195 -> 0)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: verified
date: 2026-12-07
---

What the function (or case) looked like and the exact compiler and flags:

An N64 game's 608-instruction results screen (KMC GCC 2.7.2, `-G0 -mips3 -mgp32 -mfp32 -O2 -g`): a table of rows,
then a success branch that ends in a result flag and a failure branch that shows one of two messages and returns 0.
The saved best (195) wrote the tail with a result local:

```c
        ret = 1;
        if (D_8008582C.level == 2) { ret = D_80123BCC != 0; }
    } else {
        ...
        spawnSpriteGroup(D_80085830 < 3 ? D_80058668 : D_800586AC, 0x301, setSpriteTintDefault);
        ...
        ret = 0;
    }
    return ret;
```

Its last rows: the guard's compare values in `$v1`/`$v0` where the target has `$a0`/`$v1` and the result in `$a0`
(`move $v0,$a0` at the end) where the target keeps it in `$v0`; and the failure branch's `sltiu` scheduled after the
message address instead of before it.

The source change, and the measured result before and after (scores, the judge used):

1. The result flag as constant returns, every other constant assignment of the local returned where it is made and
   the shared `return ret;` dropped: `if (D_8008582C.level == 2 && D_80123BCC == 0) { return 0; } return 1;` and
   `return 0;` at the end of the failure branch. 195 -> 60 (`fast_judge.py`, then the app's `compile_and_diff`).
   Rule (read in gcc-2.7.2 `expr.c`/`stmt.c`/`jump.c`/`local-alloc.c`): the result local is global to the blocks,
   so local-alloc allocates the compare's block-local load and constant first and gives the constant `$v0`; the
   result then conflicts with `$v0` and global-alloc's copy preference for it is lost. A `return K;` writes the hard
   return register directly (`expand_return`, "calculate value into hard return reg"), and jump.c's store-flag pass
   turns `return 0;`/`return 1;` back into the `sltu`, with the 1 set in `$v0` before the compare; a hard register
   live in the block is never given to a local quantity, so the compare moves to `$a0`/`$v1`. The same rule as
   `sn272-o1-guarded-compare-return-branch.md` (SN GCC 2.7.2 `-O1`), here reached from a result local.
   decomp-repair family `result_flag_constant_returns` writes it.
2. The failure branch's ternary argument as one call per arm (`if (D_80085830 < 3) { spawnSpriteGroup(D_80058668,
   ...); } else { spawnSpriteGroup(D_800586AC, ...); }`): cross-jumping merges the calls and leaves the compare
   before the address build. 60 -> 0, confirmed matched by the app (linked bytes identical). The existing family
   `ternary_call_arms` writes it; `prove_chain.py --families all` took it first (195 -> 135) but no family wrote
   step 1, which is why the function stalled.

From the saved best, `result_flag_constant_returns` then `ternary_call_arms` reach 0 (the library's children judged
with `fast_judge.py`: 195 -> 60 -> 0).

Failed experiments that would otherwise be repeated:

- Direct value returns without the result local (`if (lvl == 2) return BCC != 0; return 1;`, either `?:` order
  as `return`): 275. jump.c's "`if (...) x = a; else x = b;` to `x = b; if (...) x = a;`" needs the `x = a` arm
  to be one insn and no `(use $v0)` between it and the jump, so the 1 never moves before the compare.
- `if (lvl != 2) return 1; return BCC != 0;`: 475; `if (lvl != 2 || BCC != 0) return 1; return 0;`: 480;
  nested `if (lvl == 2) { if (BCC != 0) return 1; return 0; } return 1;`: 275. Nested
  `if (lvl == 2) { if (BCC == 0) return 0; } return 1;` is as good as the joined form (60).
- The failure branch with a pointer local (`text = B; if (c) text = A;`, or both arms assigning it): 690; the
  ternary reversed (`c >= 3 ? B : A`): 300.
- Scaffolding still needed by the match: a local `n = 2` for the first `D_80085830 == n` test (265 without: the
  target keeps 2 in `$s1`), and an identical-arm `if (total) { call; } else { call; }` after the row loop (681
  without). The `D_8008582C.level` alias for `D_80085830` in the tail is no longer needed (0 either way).

What is controlled evidence and what is one function:

One function, both steps judged by the app's judge. The family's unit tests are made-up C.
