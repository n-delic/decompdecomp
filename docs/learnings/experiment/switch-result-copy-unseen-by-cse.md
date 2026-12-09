---
title: Stores through a copy, sums from the switch result it copied
kind: experiment
compiler: sn-n64-281 -O2 -mfp64
evidence: observation
date: 2026-12-09
---

What the function (or case) looked like and the exact compiler and flags:

Still open, in the same 714-instruction N64 model loader (SN64 GCC 2.8.1 `-O2 -mfp64`). A switch on the allocation
kind puts the buffer in `$s1` (`j join; move $s1, $v0` in each arm). At the join: `beqz $s1, fail; move $s3, $s1`,
then six fields of the model are set from the buffer: `addiu $v0, $s1, 0x54; sw $v0, 0x14($s3)`, `addu $v0, $s1, $t4;
sw $v0, 0x18($s3)`, ... The sums read the switch result (`$s1`), the stores go through the copy (`$s3`), and `$s3` is
the model for the rest of the function. About 1,300 of the function's remaining 2,385 are this region and the
allocation it moves (with six more uses of the buffer, the buffer outranks the format flag and takes `$s1`).

cse.c canonicalises every use of either register to one of them once `model = buffer` is seen in the same extended
block (`make_regs_eqv`, `canon_reg`, which also rewrites store addresses), in cse1 and again in cse2. So the target's
sums were made where cse did not know the copy.

The source change, and the measured result before and after (scores, the judge used):

Nothing natural found yet. What reproduces the target's split (as a diagnostic, with extra code): a label with two
uses between the copy and the sums (`if (buffer != NULL) goto ok; if (stream) goto ok2; fail; return; ok2: ok:`), and
`model = buffer;` at the end of every switch arm (sums `$s1`, stores through another register) — but there the
adjacent `buffer = f(); model = buffer;` is swapped by cse (finding cse-swaps-a-constant-into-its-adjacent-copy), so
the arms load the call result into the model's register and the cross-jumped copy is `buffer = model`.

Failed experiments that would otherwise be repeated:

All 3,395-4,800 with the stores and sums in one register: `do { model = buffer; } while (0);` (a cse1 fence only),
`if (model == NULL && buffer == NULL)` and the `||` form, a second null test, the copy in both arms of an `if`,
goto shapes with one-use labels, an out-of-line `else { fail; return; }`, the buffer outliving the model (then
everything uses the buffer), `model = buffer = f()` and `buffer = model = f()` in the arms, a dead store between the
arm's set and copy (cse1 deletes it before cse2 swaps).

What is controlled evidence and what is one function:

The cse rules are read in the compiler source; the experiments are one function.
