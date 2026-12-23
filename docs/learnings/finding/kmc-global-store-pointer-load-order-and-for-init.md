---
title: scalar global stores let later pointer loads rise above them; member or array stores keep source order (KMC GCC 2.7.2)
kind: finding
compiler: KMC GCC 2.7.2 -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: verified
date: 2026-12-23
---

A 198-instruction sphere-against-plane loop stores a contact (pointer, float, byte and a three-float point) to globals
while it reads the plane through a pointer. With plain scalar externs GCC moves the pointer loads above the stores
(3680). Written as unsized arrays (`extern f32 D[];`) or one-member records, each store keeps its place: 0. A
three-element array or one record for all the values is worse (1955, 1895): the shared address is hoisted into a saved
register.

Two more edits were needed: `i = 0;` before the run of assignments that precedes the `for` (455 -> 0), and a pointer
local to the parameter's matrix rows (`mtx = body->mtx;`), which the target keeps in a stack slot (1404 -> 0).

decomp-repair PR 5223 has the first two (`global_word_store_before_table_load_member`, `for_init_to_run_start`). The
local matrix pointer is on the repair list. Evidence: one function, matched by the app's judge.
