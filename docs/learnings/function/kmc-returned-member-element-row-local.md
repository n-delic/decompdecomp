---
title: A returned &T[i].m[j] inside a search loop needs the row in a block local (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc
evidence: verified
date: 2026-12-22
---

A 36-instruction N64 free-slot search over a table of groups (four 0x48-byte slots, 0x124 bytes per group), returning
the slot's address from inside the loop. Flags `-G0 -mips3 -mgp32 -mfp32 -O2`, app judge.

The source change, and the measured result: typed group/slot records and a counted `for` took m2c's two-cursor
`do`/`while` from 780 to 10. `return &T[i].slots[j];` adds the slot's offset to the table's address first
(`addu $v0,$a0,$v0; addu $v0,$a2,$v0`); the target adds the group's first. A block with
`Group *group = &T[i]; return &group->slots[j];` scored 0 (decomp-repair rule `returned_member_element_row_local`).

Failed experiments that would otherwise be repeated (all stayed at 10): `T[i].slots + j`, `(Slot *)&T[i] + j`, byte
arithmetic in either order, integer casts, the table wrapped in an outer record, `-g`. A group pointer declared before
the loop scored 1080.

What is controlled evidence and what is one function: one function.
