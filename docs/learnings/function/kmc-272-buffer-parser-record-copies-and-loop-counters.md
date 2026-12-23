---
title: KMC GCC 2.7.2 -O2: a buffer parser's record copies as memcpy, its cursor read once, and one counter local for many loops
kind: function
compiler: KMC GCC 2.7.2 -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-23
---

A 255-instruction N64 track-data parser, `gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2` (the function's own profile, no
change). It copies a 16-byte header record out of a loaded buffer (`lwl`/`lwr` four words, then `swl`/`swr`), walks the
buffer with one `char *` cursor setting table pointers, copies a halfword count (`lb; lb; sb; sb`), copies 8-byte path
records in two loops (four and two), and runs empty byte-swap loops (`for (k = 0; k < 3; k++) { }`, kept by GCC 2.7.2
as `sll 16; sra 16; slti 3; bnez`). The saved best was m2c's draft with its undefined `M2C_UNALIGNED32` (19428).

Judged with the app's judge (`fast_judge`, confirmed by the app's `compile_and_diff`: matched):

- a typed rewrite from the target: header and path records, `memcpy(&hdr, buf + 0x32C, sizeof(hdr))` for the `lwl`/`lwr`
  runs (a builtin copy with no known alignment), `s16` counters, the empty loops as `for` loops: 19428 -> 1765.
- the cursor set from the global before the copy, `p = D + 0x32C; memcpy(&hdr, p, 16); p += 16;`, not `p = D + 0x33C;`
  after it: 1355 alone. The inlined copy's stores may alias the global, so a second read reloads it (`lui; lw`); the
  target builds the cursor from the copy's base register (`addiu $t1, $v0, 0x33C`). Reading it as `p = D;` and
  `memcpy(.., p + 0x32C, ..); p += 0x33C;` is worse (565 against 455 with the next edit).
- the halfword count copied as one block, `memcpy(&count, p, sizeof(count))`, not two byte stores: 865 alone, 455 with
  the cursor edit. A block move loads both bytes first (`lb; lb`, signed: QImode moves) and then stores both.
- the early loops (the header's slot count, the vertex loop and its inner swap loop, the slot pointer loop) count with
  the same `s16 j, k` the path loops use inside, only the path loops with `i`: 0. The target's `$a2`/`$v1` for those
  counters are one pseudo each across all the loops.

Library: from m2c's draft the chain is `unaligned_word_memcpy` 11790, `m2c_shifted_counter_shadow` 10350, then the 400
cap. decomp-repair #4974 adds `record_copy_source_global_read_once` (10150; 1765 -> 1355 on the typed source) and
`m2c_byte_pair_record_copy` (10095; both 9890). The last step needs no new rule: `prove_chain --families
loop_role_rename` goes 455 -> 125 -> 35 -> 15 -> 0 in 24 children, but an all-families run took smaller steps first
and stopped at the cap (345).

Controlled: each of the cursor and byte-pair edits was undone alone and scored (above), and the two rules reproduce them
from the C before the fix. One function.
