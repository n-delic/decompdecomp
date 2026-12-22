---
title: IDO -O1 shares a record copy's row product unless one side is pointer arithmetic
kind: function
compiler: ido-7.1 -g3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: verified
date: 2026-12-22
---

A 585-instruction N64 overlay function copies 28 members of 0xE8-byte records in a counted loop, from a record array
into the records a global pointer holds. For every member the target loads the counter once and multiplies it by 0xE8
twice (`sll 3; subu; sll 2; addu; sll 3` for the source, the same again for the destination), then `lw`/`lwc1` through
`%lo(G+off)` and `sw`/`swc1 off(P + product)`.

- `P[i].f = G[i].f;` for every member: 30160. IDO computes the product once and uses it for both sides.
- `P[(s32) i].f = ...` or `G[(s32) i].f`: 30160, no change.
- `(P + i)->f = G[i].f;` for every member: 0. `P[i].f = (G + i)->f;` is also 0: either side as pointer arithmetic
  keeps the two products apart.

decomp-repair rule `record_copy_pointer_sum_destination` writes the destinations as `(P + i)->f` in one child; on the
C before the fix its child is the fix (judged 0).

Same function: the switch on a game-mode global before the loop has no jump table here (cases 0, 1, 3). Its overlay
siblings in this session matched as plain C under the same profile at once, except that record arguments passed by
value (`lwl`/`lwr` through `$at`) needed ido-5.3 with the same flags (ido-7.1 copies them through `$tN`: 715 and 890).

App's judge. One function for the copy; the `$at` copy is the known ido-5.3 tell.
