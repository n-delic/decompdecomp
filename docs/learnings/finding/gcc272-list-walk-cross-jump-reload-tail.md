---
title: A loop entered by `j` to a doubled test (`beqz R; nop; bnez R`) is a peeled list walk entered at its reload tail (GCC 2.7.2 cross-jumping)
kind: finding
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 22-instruction N64 sound-record walk (KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2`): for each record of a linked
list, read the next link, call the record's callback at +0x18 when it is set, move on; then call a cleanup. The target:

```
j      TEST                  ; entry, straight to the tail
TOP:  lw $v0, 0x18($a0) ... beql $v0, $zero, TEST; move $a0, $s0 ... jalr; ...; move $a0, $s0
TEST: beqz $a0, OUT
      nop
      bnez $a0, TOP          ; the same register tested twice in a row
      lw   $s0, 0($a0)       ; the next link, in the slot
OUT:  jal cleanup
```

The source change, and the measured result before and after (scores, the judge used):

`while (p != 0) { nxt = *p; BODY; p = nxt; }` (570 in the app's judge) written as

```c
if (p != 0) {
    nxt = *p;
    goto test;
    do {
        BODY
        p = nxt;
        if (p == 0) break;
        nxt = *p;
test:;
    } while (p != 0);
}
```

scores 0 (also with an explicit goto loop: `if (p == 0) goto out; nxt = *p; goto test; top: BODY; p = nxt; if (p == 0)
goto out; nxt = *p; test: if (p != 0) goto top; out:`). Why, read in the 2.7.2 source:

- Every structured loop gets its exit test copied above the loop by jump.c's `duplicate_loop_exit_test` (stmt.c's
  `expand_end_loop` first rolls a leading exit test to the end and jumps to it; the copy replaces that jump). That gives
  one `beqz` at the top and one `bnez` at the bottom: no `j`.
- A loop entered by a user `goto` keeps its `j`, but cse records the first test's fall-through (`record_jump_equiv`, one
  comparison per quantity) and folds the second test into a `j` when nothing but a load separates them (200).
- In the peeled form, the goto's label sits between the load and the do-while's test, so cse cannot fold it. The final
  jump pass (`jump_optimize (insns, 1, 1, 0)` after reload, the only one that cross-jumps) then finds the peeled
  `beqz; lw; j test` identical to the `beqz; lw` that falls into `test` at the tail and turns the top copy into a `j` to
  the tail's `beqz`. reorg moves the `lw` into the `bnez`'s slot.

decomp-repair rule `list_walk_goto_reload_tail` (#4199) makes this child from the `while` form and from m2c's guarded
do-while, gated on the target's doubled test.

Failed experiments that would otherwise be repeated:

`for`, `for (;;)` with a leading or trailing break, a guarded do-while, a do-while nested in a while, a do-while whose
body starts with `if (p == 0) break;`, `&&`/`||`/comma loop conditions, a redundant `if (p == 0) break;` after the load
(570 to 960); goto-entered loops with either test spelled `(u32)p < 1`, `!p`, `(s32)p != 0`, `(u32)p > 0` and a
`continue` into the do-while's test (200 to 460): cse folds every spelling. `-O1`, `-O2 -g`, `-fno-thread-jumps`,
`-fno-cse-follow-jumps` and the SN 2.7.2 builds were all further away. The callee's stray argument (m2c's `f(p)` where
the callee reads none) did not matter: the rule's child matched with it too.

What is controlled evidence and what is one function:

One function; the mechanism (dup, cse's fold, cross-jumping) was read from the compiler source and the `-dj`, `-ds`,
`-dg` and final jump dumps of each candidate, not tested across a corpus.
