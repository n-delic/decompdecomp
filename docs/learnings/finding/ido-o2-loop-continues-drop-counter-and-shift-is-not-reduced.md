---
title: IDO -O2 drops a loop's counter when each null test is a `continue`, and never strength-reduces a shifted index
kind: finding
compiler: ido-7.1 -O2 -mips2
evidence: verified
date: 2026-12-24
---

A 96-instruction N64 search over a grid of 0x4C-byte records, each with a list of 0x20-byte entries, that collects the
ids it finds (ido-7.1 `-O2 -mips2 -G 0 -non_shared`). The target's outer loop has one stepped register, the byte offset
(`addiu $t2, $t2, 0x4c`), and computes the bound `w * h * 0x4c` again on every path (`sll; addu; sll; subu; sll`, a `b` from
each null test to one `slt $at, $t2, $v0; bnel`). Its inner loop indexes with `lw base; sll 5; beq key; addu; lhu` and
steps only the counter.

What decides it, from the typed draft (a plain nested `for` with `if (e != NULL && e->h != NULL) { .. }`), isolated judge,
the match confirmed by the app:

- `if (e == NULL) continue; if (e->h == NULL) continue;` in place of the block: 6658 -> 2144. With the block uopt keeps the
  counter beside the offset and compares the counter; nested ifs compile like the block (6658).
- the tested member held in a local, read through it in the inner loop and loaded again after the store (`h = e->h;`):
  2144 -> 1885 (alone, 5065).
- the entry's address in a pointer local before the `||` test, as a byte sum with a shift, `p = (Rec *) ((u32) h->a + (j << 5));`:
  1885 -> 0 (without the held member 1360, alone 4655).

`&h->a[j]`, `h->a + j` and `(u8 *) h->a + j * 0x20` are all strength-reduced into a second stepped register (`addiu 0x20`) and
score 805 to 1615 in the same place; only the shift is left alone.

Failed: goto loops for the outer loop. They give the single offset too, but the inner loop's back edge and registers then
stay wrong (1655 at best); the structured loops with the same gotos as skips are 1110, and the plain `for` with `continue`s
gives the same code as those. A shift-chain bound does not mean the source had a `goto`. Also no better: declaration order
(12 orders), ido-5.3, `-O1`, `-O3`, `-g3`. `n++;` on its own line after the store that uses it moves the `addiu` below an
`andi` (120); `G[n++] = ..` or the two on one line is 0.

decomp-repair rules `ido_loop_guard_continues_held_member` then `ido_loop_element_pointer_shift_sum` (#5259) take the typed
draft 6658 -> 1885 -> 0; from the m2c goto form, `clean_rewrite_structure` (1655 -> 1110) and the second rule reach 0. One
function; the subsets above were each compiled, so the edits' effects are measured, but other loops are not.
