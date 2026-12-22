---
title: A text encoder's trimmed length written back into its dead u8 parameter, and m2c's buffer cursors as index loops (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

An 80-instruction N64 leaf, KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2`, the function's own profile (unchanged). It
takes `(u8 *dst, u8 *src, u8 n)`. It trims trailing zero bytes from `src`, copies the rest backwards into a 64-byte
frame buffer (a zero becomes 0xF) and notes whether any code is at least 0x42. It then writes each code through a
`u16` table: as two bytes after an 0xFF marker when one was that large, otherwise as one byte. The 0x48-byte frame
holds only that buffer. The matched file neighbour just before it (a table lookup with `while (i-- > 0)` loops on
the same kind of arguments) set the style.

The source change, and the measured result before and after (scores, the judge used):

The saved best was m2c's draft with search scaffolding, at 1002. I wrote the function from the target as plain
index loops, and `fast_judge` scored each edit:
1. `buf[72]`, separate counters `i`/`j` and a `u8 len = i + 1;`: 82.
2. `buf[64]`: 80 (the frame is the buffer plus 8 here).
3. One counter `i` reused by all four loops: 30. `wide` and `len` are left in each other's registers (`$t0`/`$t1`).
4. `n = i + 1;` in place of `len`, so the trimmed length goes into the dead `u8` parameter. That gives it the
   parameter's references, and it outranks `wide` (`explain_regs.py`: `wide` 4 refs/29 live, 0.28, against `len`
   3/26, 0.12): 0. The app's judge confirmed it.

From the 30 state, `dead_parameter_narrow_copy` on decomp-repair main gives edit 4 exactly as its first child. The
pinned 0.6.716 doesn't have it, and its `prove_chain` reaches 0 only with a `do { } while (0)` fence around
`len = i + 1;` (`operation_scope_depth`).

From the m2c draft I reduced the gap to six JSON rules (decomp-repair #4234, #4236, #4239, #4240). Each rule's first
child, applied in turn: 1002 -> 597 (`m2c_field_byte_cursor_pair` site 2: `M2C_FIELD(p, s8 *, 0) = a; ...
M2C_FIELD(p, u8 *, 1) = b; p = p + 1 + 1;` with statements between the stores), -> 397 (`halfword_scaled_word_read`:
m2c's `*((x * 2) + D)` through `extern u8 D[]` where the target has `lhu`), -> 247 (`signed_byte_pointer_ff_store`:
`*arg0 = 0xFF` through `s8 *`, `li -1` against the target's `li 0xff`), -> 152 (`counted_cursor_buffer_index`: the copy
loop's cursor as `buf[i]` and the test on m2c's cached `m = E & 0xFF`; the pointer alone 190, the bound alone 295,
both 70 on a later state), -> 87 (`buffer_cursor_walk_counter`: the counter-less `p = sp; do { .. *p .. } while ((s32)
p < (s32) (n + sp))` as a block-local counter loop), -> 85 (`leaf_scratch_frame_array`: m2c's `u8 sp[256]` sized to
the frame in a leaf that saves no register). The pinned library then finds `merge_disjoint_temporaries` 35,
`explicit_loop_backedge` 5 and `byte_pointer_sum_staged` 0 (`prove_chain --max-judged 1200`; the default cap of 400
stops one step short).

Failed experiments that would otherwise be repeated:

- `len` declared before `wide`, `len` as `s32` read as `(u8) len`: 30 each, the same registers.
- `wide = 0;` after the trim loop or in the second loop's header: 690.
- On the draft, resizing `sp[256]` alone changes nothing (1002 either way). `scratch_frame_array` never fires on a leaf
  with no saved register.
- On the draft's 70 state, indexing the trim loop's store cursor (`sp[var_a2]`) alone: 105 in the do-while form, 950 in
  the goto form. Only the wide branch's walk written as a counter moved it (70 -> 5). The last row (`addu $a3, $a2,
  $sp` operand order) was `(u8 *) (var_a2 + (s32) sp)`; `sp + var_a2`, `&sp[var_a2]` and `&var_a2[sp]` all stay at 5.

What is controlled evidence and what is one function:

All of this is one function. The scores are the app's judge (`fast_judge.py`, then `compile_and_diff` for the
match). The rule children were checked with an already built decomprepair 0.6.1134 to be the hand edits byte for
byte. The register priorities come from `explain_regs.py`'s greg table. I didn't check in the compiler source why the
frame is the buffer plus 8 in the clean source but equal to the array in the draft.
