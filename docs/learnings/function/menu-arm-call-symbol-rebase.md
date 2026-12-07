---
title: a menu state machine 45 -> 0 (xor temp in an other-block local, arm rebased onto its label's call symbol)
kind: function
compiler: sn-n64-272-0001 -G0 -mips3 -O1
evidence: observation
date: 2026-12-07
---

What the function (or case) looked like and the exact compiler and flags:

A 1,233-instruction menu state machine (a big `switch` on a menu state byte), SN GCC 2.7.2 (`sn-n64-272-0001`),
`-G0 -mips3 -O1 -mgas -meb -mhard-float`, the function's own profile (unchanged). Saved best 45: nine register rows,
in two places.

The source change, and the measured result before and after (scores, the judge used):

1. Pad latch `changed = pressed ^ last; last = pressed & 0xFFFF; pressed = last & changed;`: the xor result took `$v0`
   because local-alloc tied it to the dying load of `last`. Writing it into a local that another block also uses
   (`temp_v0_2`) makes it a global pseudo, allocated after the block's locals, so it lands in `$v1` (45 -> 35), and
   `changed & last` operand order (35 -> 30). The library already does both: `disjoint_local_merge` then
   `stored_global_readback`.
2. An `else` arm `ms[0] = ms[1]; ms[2] = 5; ms[1] = 4;` (M2C_FIELD on `&menuStates`) falls into a label whose run is
   `p = &D_800BCFAC; startMenuAnim(p, 3, ...)`, where `&D_800BCFAC == &menuStates - 0xF1` (the function passes
   `&menuStates - 0xF1` to the same callee elsewhere). The target keeps the arm's base in `$a0`, ours in `$v1`. Rebasing
   the arm's accesses onto `&D_800BCFAC` (offsets `+0xF1`) AND giving the arm its own `startMenuAnim(&D_800BCFAC, ...)`
   plus a `goto` past the label's call: 30 -> 1 (every instruction right). cse writes the call's argument from the arm's
   base, so the base dies into `$a0` and local-alloc suggests `$a0` for it; jump2 cross-jumps the copy back into the
   label's call. New decomp-repair family `label_call_arm_rebase` (PR #2808).
3. The 1 left was a jump-table entry: `case 2: x = 0; /* fallthrough */ case 42: return 1;` cross-jumped the wrong way
   after the change; writing `return 1;` in case 2 too gave 0 (`shared_return` finds it).

Failed experiments that would otherwise be repeated:

- Rebase alone (30), call copy alone (`&menuStates - 0xF1` gives `addiu` and 2950; `&D_800BCFAC` gives 30), base
  written from `gSlotMenuState - 1` (30), array form (860), pointer locals for the base (1150-1170: cse folds a user
  pointer set to a symbol into absolute `lui/sb` addresses).
- prove_chain over all 3,826 library children at 30 found nothing before the new family.

What is controlled evidence and what is one function:

One function. The `$a0` mechanism is a hypothesis read from local-alloc.c (`combine_regs` hard-register suggestions),
consistent with the dumps, not traced insn by insn.
