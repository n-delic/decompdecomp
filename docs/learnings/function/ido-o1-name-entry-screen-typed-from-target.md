---
title: an IDO -O1 name-entry and controller-pak screen (7749 instructions), 205839 to 13182 at the first compile of a typed rewrite, then five rules to 0
kind: function
compiler: ido-5.3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-22
---

What the function looked like: one player's name-entry screen, with its controller-pak save panels. It switches on a mode byte, fills an
array of 0x38-byte menu items for its error panels, walks linked lists of saved names, calls the pak library and tests the error nibble
`(status >> 4) & 0xF` of its result, and draws the typed name letter by letter. The saved best (205839 in the isolated judge) was m2c's
draft. No profile change was needed. The app recorded the match.

**Typed rewrite from the whole target: 13182 at the first compile.** As for the 3939-instruction drawer
(`ido-o1-menu-screen-drawer-typed-from-target.md`), the draft gave the control flow and the assembly gave every type: records for the
items, names, list nodes, saves and pak headers; locals in the block that uses them, in descending order of their stack homes; `for` with
`break` for m2c's `loop_N:` with an exit block; `switch (kind & 0xF)` with the cases in body address order.

**From there, five shapes, each a rule in decomp-repair #4684.** Best child each time, no hand edit:

| what the rows showed | the C | rule | score |
|---|---|---|---|
| `beqz $t7; nop; lw $t8, 0x9C($sp); sra; andi; bne`: the value just tested is read from the stack again | `if (E == 0) { } else if (E == 5) { WORK }`, not `if (E && E == 5)` or two nested `if`s | `ido_reread_nonzero_test_empty_then` | 5292 |
| the counter and the element loaded again after a loop body's two tests | `if (n[j] == 0 \|\| j == 8) { continue; } WORK`, not `if (n[j] != 0 && j != 8) { WORK }` | `loop_and_guard_continue` | 2882 |
| `%lo` of one global before the `lui` of the next, in the other order | `T[8].flags = 8; P[0] = Q[0];`, the order at all nine such places; the rewrite had two reversed | `literal_member_store_before_global_copy` | 1202 |
| one `sw $zero` too many before a loop | the counter set once: `m = 0; done = 0; for (; ..)`, or both in the header | `for_header_repeated_counter_init` | 60 |
| `lui $at, %hi(G)` before the `andi 0xFF`, and the `sb` in the branch's slot | `G &= ~(1 << c); if (G == 0)`, not `if ((G &= ~(1 << c)) == 0)` | `compound_assign_test_apart` | 0 |

- **A new block is what makes `-O1` read a local again.** The empty arm and the `continue` guard both put a label or a jump between the
  test and the use. Nesting the `if`s doesn't: that kept the register. This is read from the output, not from the compiler's source.
- The same nibble test elsewhere in the function is a plain nested `if`, so take the empty arm only where the target reloads.
- **What the shipped rules do with the raw draft.** The `m2c_*`, `goto_*`, label and `sp` rules, best child each step, take it from 205839 to
  129526 and stop: the frame is 0x228 for 0x220, leftover temporaries hold homes, and five 0x20-byte headers are three loose locals each.
  Turning only the headers into arrays made the frame 0x288. The combined step is on the repair list (1797977574-4241).
- On that raw draft the reread rule alone makes the score worse (205839 -> 209769), so it pays only after the frame is right.
- What the match still leans on: the empty arm, a float constant read through its `extern`, unused locals for three unused homes, and one
  pad pointer computed from a byte offset.
