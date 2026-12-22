---
title: IDO -O2, one allocation carved into ten objects: the cursor is the call's own result, stepped past the last object too, and the size is summed from 0
kind: function
compiler: ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-22
---

A 199-instruction N64 scene allocator: one block taken for ten objects (matrices, lights, viewports, a scene, a world, nodes, a camera,
items, their pointer table, geometry), then every record filled. Its profile was `-O1` and its saved best a stub (18707 after 183
attempts); loads used at once and values kept in registers say `-O2 -mips2`.

Symptom: each object's address made from the previous one's (`addiu $t3, $v0, 0x80; addiu $v1, $t3, 0x100; addiu $t5, $v1, 0x20; ..`), the
allocation stored to two homes, and `or $a0, $zero, $zero; jal; addiu $a0, $a0, 0x150C` for the size. Ours folded every address to the
allocation (`addiu $v0, $t4, 0x388`, fields at `0x1a4($t4)`).

Written with typed records from the target (isolated judge; the app recorded 0 through `suggest`):

1. One local an object, each from the one before: 8997 with a constant size, 8867 with the size summed.
2. One byte cursor that is the call's result itself: `p = alloc(size); if (p == NULL) { return NULL; } mem = p; mtx = p; p += 2 * sizeof(Mtx);
   light = p; p += ..`: 2731, with the fills' bodies on their `for` line. Started as a copy (`mem = alloc(); if (mem == NULL) ..; p = mem;`)
   it is folded like the rest (8867).
3. The cursor stepped past the last object as well (`geom = p; p += 9 * sizeof(Geom);`): 0. Without it the last object's address is the
   cursor's last value and takes the cursor's home.

The other things the match needs, each undone alone on the exact source:

| undone | score |
| :-- | --: |
| the last step of the cursor | 2731 |
| the viewport loop over a byte offset (`off += 0x10`) instead of a subscript | 2450 |
| a store of a value kept in the frame written where the target's `sw` is, not where its reload is | 800 |
| the fill loops' bodies on lines of their own | 710 |
| the viewport loop counted with the inner loop's local instead of the outer's | 570 |
| byte fields signed (`s8`): the shared constant 1 goes to another register | 420 |
| the size summed in fewer than about eight parts | 105 |
| the void callee declared to return a value (`$v0` left out, `$v1` used) | 210 |

The size: `size = 0; size += A; size += B; ..` keeps its 0 only when it has enough unsigned parts, as `sizeof` gives. Six `U` literals or fewer
105, eight 0; ten signed literals 105. Nothing between was measured.

Failed, all 8867 and compiled alike: each address through `(s32)`, `(u32)` or `(u8 *)`, `&prev[n]`, `prev + 1`, `K + (u32) prev`, an update in
place of a copy (`b = a; b = b + K`), an integer cursor started as a copy. `do { } while (0)` or `if (1) { }` round each step: 11563.

From m2c's draft (15652): the cursor is on the repair list (free number of links, the last step a subtraction), 10518 with it; then
decomp-repair #4550's rules `m2c_field_ptr_index_byte_type` 8553, `unrolled_two_value_fill_for` 4760, `goto_peeled_word_fill_for` 4760,
`offset_do_while_next_counter_for` 6463, `spilled_value_store_at_its_reload` 6492, the void callee 6292, then the draft's aliases dropped
966, one counter 570, a `void **` stepped by one element 420, `u8` bytes 0. The library reaches 0 from 420 by itself.
By itself the library goes from 6292 to 1281 (2500 variants judged) and stalls there on two cursors m2c keeps in two locals each
(`temp_t2 = cursor; .. var_t2 = temp_t2;`); decomp-repair #4555's `once_set_pointer_copy_drop` takes them, 1281 -> 936 -> 0.

One function; why uopt folds a chain that starts at a copy and not one that starts at the call's result (another block, across the
NULL test) is a hypothesis, read from these compiles.
