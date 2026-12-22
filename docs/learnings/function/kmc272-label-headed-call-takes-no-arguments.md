---
title: A call whose jal heads a label and leaves its slot a nop takes no arguments, even with $a0 already zero
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

A 52-instruction N64 scene starter: when no scene actor exists it clears a counter and two words, then either spawns
one actor batch (play mode 6, or two flags set) or calls a setup helper and spawns another batch, and clears a dirty
flag. The saved best scored 200 with one differing row: the target's `jal` to the helper, which heads the label the
two "else" branches reach (`.L...:` right after an unconditional `j` and its slot), has a `nop` in its slot; ours had
`move $a1, $zero` there. The C called the helper as `helper(0, 0);` on an unprototyped declaration.

The helper takes no arguments: its body writes `$a0` and `$a1` before reading either. `$a0` is 0 at the call in the
target only because reorg filled the earlier `beq` (play mode 6) slot with `addu $a0, $zero, $zero`, the first
argument of the batch spawn on the branch's target path, which is dead on the fall-through. m2c read that as an
argument. Writing `helper();` was exact: 200 -> 0 in the app's isolated judge, confirmed matched by the app.

Failed experiments, same flags: `helper(0);` keeps `move $a0, $zero` in the slot (one row, as before). The pinned
library (v0.6.716, `prove_chain --families all`, 180 children) and decomp-repair main before #4116 (0.6.1125 `propose`)
offered no child below 200: the rule `call_no_argument_registers_set` only took a `jal` that follows a branch with no
label between them.

Controlled: the rule's widened guard (decomp-repair #4116) gives the one child on the saved best and none on the
matched source, on a listing where a branch into the label sets `$a1` in its slot, or for a call whose label a
fall-through reaches. One function. Reading the callee's first instructions for `$a0-$a3` reads before writes is the
quick check that dropping the arguments is faithful.
