---
title: A controller pak poll whose retry dialog is a while (1) level, so loop.c spills the text loop's invariants
kind: function
compiler: KMC GCC 2.7.2 -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags:

A 675-instruction N64 controller pak poll (KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2`, frame 0x120): a loop over four
controller slots reading libultra's `OSContStatus` bytes, an `OSPfs` local (0x68 bytes at `0x18($sp)`, copied to and from
two `OSPfs` arrays by 16-byte word loops), `osPfsInitPak`, `osMotorInit`, `osPfsRepairId`, `osPfsFindFile`, and an error
dialog that retries the repair and then draws a "repaired" message for 90 frames. The saved best was m2c's draft at
15632; nine pointers strength-reduced from the slot index are spilled to 8-byte slots (`0xAC`..`0xF4($sp)`, the word at
+4). Read in the target: `$s5` holds 1 and `$fp` -1 (hoisted constants), and the text address and the constant 3 are
loaded again at every use (`lui $a0; addiu $a0`, `lui $a2; addiu $a2`, `addiu $t1, $zero, 3`): spilled pseudos with a
constant equivalence, rematerialised by reload in `$t1`/`$t2`, the function's reload registers.

The source change, and the measured result before and after (scores, the judge used):

The app's judge (`fast_judge.py`, then `compile_and_diff`), in order:
- A typed rewrite from the target (records for `OSPfs` and the status bytes, indexed per-slot arrays, the matched
  sibling's dialog and text loops copied): 15632 -> 8401; the first loop as `for (..) { if (x[i]) goto poll; }`: 8392.
- The status bytes read as `((volatile u8 *) G + 0x20B)[i << 2]`: 4664. Plain reads let cse share the load and combine
  fold `!(s & 1) || (s & 2)` into one `lhu; andi 3; beq`. decomp-repair rule `byte_array_offset_subscript_volatile`
  (#4829) makes this step from both the earlier and the final source.
- The dialog's cancel block (clear the slot's bit, relock, `menuItemActive[i] = 1`) written in the unplug arm before
  that arm's `menuItemActive[i] = 0`, as `if (0) { cancel: .. } else { .. }`, reached by `goto cancel;`: 2450 -> 1635
  (the target has the block there; a `goto` into the shared tail 1255 at the end, the tail written out twice 2703).
- The colour word in GPACK order with `& ~0x7FF` (the target keeps -0x800 in `$s0`): 1035.
- The dialog as `while (1) { do { .. } while (!dlg(i, &choice)); ..; if (ret != 0) { ..; continue; } ..; break; }`
  instead of a `dialog:` label and `goto dialog;`: 1035 -> 85.
- `(u16)` on the colour argument: 85 -> 0. The library's existing `or_pack_pair_stage` reaches 0 from m2c's grouping
  too.

Why the `while (1)` level matters (loop.c, read in the dumps and the source): `threshold` starts at 61 (60 non-fixed
registers, the loop has calls) and drops by 3 per move, and `move_movables` doubles `insn_count` for good every time it
looks at an insn an inner loop already moved (`moved_once`). With the goto form the slot loop (453 insns) sees the text
loop's constant 3 first (906) and then the text address (1812, life 31): `threshold * 31 < 1812`, so the address stays
in the text loop's preheader and takes `$s1`. With the dialog a loop of its own, the invariants are moved by that level
first and end up spilled, as in the target.

Failed experiments that would otherwise be repeated:

The text loop as a goto loop (no hoist, but the slot loop then loses the inner search's `-1` hoist and `$fp`): 2839.
`for`, a ternary flag, an `s32` flag, without the casts: no change (1035). The status test bytes as named scalars
(`p2ModeFlag`, ...) instead of `D_801410DC[1..3]`: 2625 (strength reduction changes). The dialog as `for (;;)` with the
tests turned into breaks: 1315.

What is controlled evidence and what is one function:

One function. The volatile step is reproduced by the rule on two states (8392 -> 4664, 3753 -> 0); the loop.c
threshold arithmetic is read from this function's `loop` dump against the 2.7.2 source, not tested on others.
The `if (0)` block is scaffolding standing in for the original's structure; repair requests 1797996213-d1df (the
`while (1)` level) and 1797996213-b067 (the in-place cancel block) are on the repair list.
