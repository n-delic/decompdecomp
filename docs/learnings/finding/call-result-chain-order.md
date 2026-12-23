---
title: A call's result stored to two places: write it as one chain in the target's store order
kind: finding
compiler: KMC GCC 2.7.2 -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: controlled
date: 2026-12-23
---

A 180-instruction N64 object set-up: it allocates a record, keeps it in a local and an object member, then stores each
loaded model to a record member and an object member. KMC GCC 2.7.2 -O2 -g (`-g` leaves the `jal` delay slots empty).

- `p = alloc(n); o->data = p;` stores the local's register (`sw $s0, 0x5C($s2)`); the target's `move $s0, $v0;
  sw $v0, 0x5C($s2)` is `p = o->data = alloc(n);`.
- `o->model = r->a = load(x);` and `r->a = o->model = load(x);` differ only in which `sw $v0` comes first: the chain's
  inner target is stored first.
- Both were needed with `switch ((u32) x)` for the `beq 1; beqz; beq 2` dispatch and the last `if (x != 2) { load } else
  { table = -1; }` (the `beql` with `li -1` in its slot). Library `case_guard_arm_swap`, `unsigned_switch`,
  `branch_orientation`: 2595 -> 105; the two chain forms (rule `call_result_chain_order`): 105 -> 0.

Controlled: the last step is one child of the rule, judged 0; the rest is one function.
