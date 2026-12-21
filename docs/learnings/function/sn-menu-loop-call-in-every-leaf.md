---
title: A pointer in $a0 where the target has $v1: the call it feeds belongs in every leaf of the if tree (menu loop, 20 -> 0)
kind: function
compiler: sn-n64-272-0006 -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: verified
date: 2026-12-21
---

What the function looked like: a 163-instruction N64 menu loop (SN GCC 2.7.2, build 0006). An `if`/`else` tree tests a
flag word (`andi`, `beqz`) and picks a callee's two arguments; m2c writes them as locals and one call after the tree:

```c
if (flags & 0x20) {
    y = 1;
    if (flags & 0x40) { x = G; } else { x = G; y = 0; }
} else {
    y = 1;
    if (p->c & 0x20) { x = p->w; } else { x = p->w; y = 0; }
}
show(x, y);
```

The saved best stood at 20 after 61 attempts, with four register rows in the inner `else` tree and nothing else: the
target loads `p` with `lw $v1`, then `lhu $v0, 0xc($v1)` and `lw $a0, 0x1c($v1)` in both leaves; ours had `p` in `$a0`.

The source change: the call in each leaf with the values themselves, `show(p->w, 1);` / `show(p->w, 0);` (and
`show(G, 1);` / `show(G, 0);` in the other arm). 20 -> 0, byte-identical in the isolated judge and in the app. The
function's last call was already written that way, which was the hint.

Why. `x` is copied to `$a0` for the call, so its pseudo prefers `$a0`. `p` dies in `x = p->w`, and global.c's
`expand_preferences` merges the preferences of a pseudo that dies in an insn with those of the allocno the insn sets when
the two do not conflict, so `p` prefers `$a0` as well and gets it. The greg dump of the 20 lists `p`'s pseudo as
"prefers hard reg 4"; the exact source's lists no preference at all. With the call in the leaf the load sets `$a0`
itself, which is not an allocno, so there is nothing to merge, and `p` takes the first free register after `$v0`.
jump2 then cross-jumps the leaves' `jal`s into the one the target has. The rule was read in the 2.7.2 source of the KMC
build; SN's own source is not published, and its dumps agree with it.

Measured controls, all in the isolated judge:

- the call in the inner `else` tree's two leaves only, the outer `then` arm still ending with `show(x, y);`: 0;
- the same with `y` kept as a local and only `x` replaced (`show(p->w, y)`): 0, so `x` is what decides;
- one call per outer arm with the locals kept (`x = p->w; ... show(x, y);` at the end of the inner tree): 20, so moving the
  call is not enough, the local has to go.

Failed before this (the function's notes, 61 attempts): a pointer local for the record in that branch, typed both ways,
used for the test only or for the loads too (20), and the pointer read before `y = 1` (20): the pointer still dies
in the load that sets `x`.

The library: `nested_assign_call_arms` walks such a tree for one argument with literal values, `joined_call_arm_split`
and `selected_argument_call_split` take one flat choice, and `call_into_each_arm`, `join_call_into_arms` and
`arm_tail_call_locals` move the call but keep the locals (none of their six children improved on 20). decomp-repair
`leaf_assigned_call_arguments` splits the tree for several locals, with defaults a later leaf overwrites.
Run on the saved best, its children judge 0 (the whole tree), 20 (only the outer `then` arm) and 0 (only the `else` arm).

Verified: the match. One function: that the same edit fixes other `$a0`/`$v1` pointer rows.
