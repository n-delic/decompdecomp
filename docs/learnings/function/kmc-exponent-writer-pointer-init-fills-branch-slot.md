---
title: A buffer end pointer set before the if fills the branch's slot, leaving p++ above the test (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags: an N64 printf exponent writer of 55
instructions (KMC gcc 2.7.2, `-G0 -mips3 -mgp32 -mfp32 -O2`). It stores the code letter and the sign through a cursor,
then for `e < 10` stores `'0'` and one digit. Otherwise it writes the digits backwards into a 0x134-byte stack buffer and
copies them out. It returns the cursor. Its target has `sb $v0, ($a0); addiu $a0, $a0, 1; slti $v0, $a1, 0xa; bnez $v0;
addiu $a2, $sp, 0x134`: the sign's `p++` sits above the test and the buffer's end address is in the branch's delay slot.

The source change, and the measured result before and after (scores, the judge used): a plain rewrite with
`q = buf + 308;` as the first statement inside `if (e >= 10) {` scored 60. reorg had put `addiu $a0, $a0, 1` (the
`p++`) in the slot. The same source with `q = buf + 308;` set before the `if` scored 0. In both, sched2 orders the
block `sb; addiu $a0; slti; bnez`. reorg.c's `fill_simple_delay_slots` scans backwards from the branch and takes the
first insn that neither feeds nor is fed by what it skips. With `q` set inside the `if`, that insn is the `p++`. With
`q` set before the `if`, its `addiu $a2, $sp, 0x134` is in the block, and that is what the scan reaches first. (The
scan stops only at a label, jump or barrier, `stop_search_p`; I read that in the compiler's source.) m2c's draft
already had the pointer set before the `if`; my rewrite had moved it in. So when the target fills a conditional
branch's slot with an address or constant that only one arm uses, and leaves an earlier independent insn above the
compare, set that value before the `if`.

From the saved best (the m2c draft, 872), three more edits were needed, and each alone is no better:
- the offset stores through m2c's copies of the cursor (`temp = arg0 + 1; M2C_FIELD(temp_a0, s8 *, 1) = ..`) as
  `*p = v; p += 1;` on each path: 872 -> 317, together only. Queued for a builder as 1797922829-5b12, which extends
  d2f4.
- the search's frame pad and the `u8 sp134` scalar m2c named for the buffer's end, written as one 0x134-byte buffer
  and `buf + sizeof buf`: 317 -> 315, or 2 -> 0 last. GCC rounds a large array's slot to 8 bytes, so no byte declared
  after the pad can sit at 0x134. decomp-repair rule `frame_pad_byte_end_address` (#4228).
- the arm's early `return p;`, with m2c's duplicate return node `w = p; if (..) { ..; return p; } return w;`, and the
  tail's `return p;` as `if (e >= 10) { .. } else { .. } return p;`: 315 -> 0. With two returns GCC emits the tail's
  last step straight into `$v0` (`addiu $v0, $a0, 1`); with one it keeps `addiu $a0, $a0, 1; move $v0, $a0`.
  decomp-repair rule `early_return_tail_else` (#4230). `guard_shape` joins the paths through a new `ret` local and
  scores 575.

Failed experiments that would otherwise be repeated: the sign stored in each arm (`*p++ = '-'` and `*p++ = '+'`).
jump2 cross-jumps the two tails and deletes the old join label, so the slot is the same (60). An unused label before
the test is deleted (60). `while`/`for` spellings of the digit loop with `q` set inside the `if` scored 60, and the
copy loop as a `do`/`while` scored 560. The SN 2.7.2 builds (`sn-n64-272-0001`, `-0004`, `-0006`, all three flag
sets) scored 540. `stack_object_extent` (`char sp134[4]`) keeps the address at 0x130 and scores 2.

What is controlled evidence and what is one function: one function, every score from the app's exact judge. The slot
rule is read from reorg.c and agrees with the 60 -> 0 pair, which differs only in where `q` is set.
