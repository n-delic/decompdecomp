---
title: IDO -O1 a returning else arm after the loop's test is m2c's goto loop, a do/while in the game; a pre-incremented index belongs in an element, not a byte sum
kind: function
compiler: ido-5.3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 210-instruction N64 menu cursor routine over an array of 0x38-byte records, IDO 5.3 `-O1 -mips1 -G 0 -non_shared
-Xcpluscomm -Wab,-r4300_mul`. The saved best stood at 755: one block of nine instructions (a call and `lw $v0; b`) after
the loop's `bne` where the target has it before the step, and one `addu $t8, $t7, $s0` for `addu $t8, $s0, $t7`.

The source change, and the measured result before and after (scores, the judge used):

`fast_judge.py`; the last row also by the app's `compile_and_diff`:

| Source | Score |
| --- | --- |
| saved best | 755 |
| the goto loop as a `do { } while` (below) | 5 |
| the byte sum as an element (below), alone | 750 |
| both, either order | 0 |

- **The loop.** m2c wrote `if (T != K) { loop: ..; if (c) { ..; i += 1; if (T == K) { goto out; } goto loop; } else { f();
  return i; } } out:`. IDO lays code out in source order, so the arm that returns came after the loop's test. The game's is
  `do { ..; if (c) { .. } else { f(); return i; } i += 1; } while (T != K);`: the returning arm stands before the step.
- **The step in the test.** `(*(u16 *) ((s8 *) (p + (++i * 0x38)) + 0x24))` adds the scaled index first; an element of a record
  array, `p[++i].flags`, has the base first. `(p->e + ++i)->flags`, `&p[..]`, integer sums and either written operand order
  all keep the index first (5): only the subscript changes it.

decomp-repair has both as rules, `goto_loop_else_return_do_while` and `preincrement_offset_record_index`; the two take the
saved best to 0.

Failed experiments that would otherwise be repeated:

- `[++i]` on a view `struct { struct { .. } e[1]; } *` cast from a byte pointer gives the counter a saved register
  (`$s1`, 1527 alone and 642 with the loop fixed), while `[(i += 1)]` and `[(i = i + 1)]` on the same view are exact. On a
  pointer to the record itself `[++i]` is exact too.
- `i += 1;` as a statement before the test: 655 (the counter is stored and loaded again; the target uses the register).
- The one-line `do { r[i].x = K; } while (0);` around each of four stores in the loop is needed: without them (and without
  those around `i = 0;`) the source is 4 instructions short (910), the element's address being shared between the stores.
- `prove_chain.py --families all` judged 400 of 527 children of 755 with no step, and none of the 204 children of a newer
  library's `propose` was better.

What is controlled evidence and what is one function:

One function, verified by the app's judge. The scores are controlled (one edit at a time on the same compiler and
flags). Why the subscript evaluates the base first is not known; only the output was seen.
