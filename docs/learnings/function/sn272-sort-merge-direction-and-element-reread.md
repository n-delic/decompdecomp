---
title: a wrong sort direction and a local where the target reloads the element, hidden by the wrong compiler build
kind: function
compiler: sn-n64-272-0006 -G0 -mips3 -O2 -mgas
evidence: verified
date: 2026-12-21
---

What the function looked like: a 106-instruction free-list compactor of an N64 game's block allocator. It drops empty
blocks from a list, copies the rest into a local array, sorts the array by address with an exchange sort of two `s16`
counters, then merges neighbours and starts again after each merge. The epilogue ends `jr $ra; nop`. SN GCC 2.7.2 build
0006, `-G0 -mips3 -O2 -mgas`; it was saved under KMC GCC 2.7.2 `-O1 -fschedule-insns -fschedule-insns2` at 530.

The source change, scored by the app's judge under the 0006 profile from the saved best (260):

- `q = arr[i + 1];`, read in the test, the body and the call, written as `arr[i + 1]` at each read: 180. The target loads
  the element twice, `lw $a2, 4($a0)` for the test and the size, and `lw $a0, 4($a0)` for the `jal` after the store
  (decomp-repair rule `array_element_local_reread`).
- The sort's test the other way round, `arr[i]->key < arr[j]->key`: 160. The saved best sorted the wrong way. Both
  directions give the same instructions, with the registers of the two loads exchanged (`lw $a1, 0($t0); lw $a0, 0($a2)`),
  so only the load order says which is right (rule `exchange_sort_compare_order`).
- The inner loop's cached bound `n_copy = n;` dropped, `j < n`: 45. The compiler makes the copy itself (`addu $t2, $v1,
  $zero`) when it moves the sign-extended bound out of the loop (`call_operand_load_inline`).
- The three `do { } while (0)` fences opened: 0 (`fence_open`).

Failed experiments that would otherwise be repeated: the finished source scores 1215 under the KMC profile and 861 under
build 0004, both worse than the saved best there (530 and 686), so a search under either one walks away from it. Opening
the fences first makes the saved best worse under 0006 too (260 -> 380). The merge loop as `for (i = 0; i < n - 1; i++)`
with `i = 0` in the body is a different program (it starts again at 1) and scores 220; the target steps in the `else`.

What is controlled evidence and what is one function: every subset of the four edits was judged under the three
profiles; only all four together are exact, and only under build 0006. One function.
