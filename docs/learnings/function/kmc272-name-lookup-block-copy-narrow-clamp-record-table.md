---
title: A bank-range name lookup is a builtin block copy, a byte parameter's own clamp and a record table read by the counter (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 103-instruction N64 name lookup, KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2` (the project's profile, unchanged).
It copies a name into a 24-byte stack buffer (`copyBoundedString(buf, name, 0x10)`), or, for a NULL or empty name, an
11-byte default name from a global (`lui; addiu a1; lw 0; lw 4; lh 8; sw; sw; sh; lb 0xA; sb`). It clamps a byte start
bank to 0 (`sll 24; sra 24; nor; sra 31; and`) and the end bank to `gBankIndex - 1`, then runs `binarySearch` over
8-byte rows of two parallel word tables (`lui; addu; lw %lo(A)` and `lui; addu; lw %lo(B)`, B = A + 4) until it finds
the name. It returns `(found - A[i].m0) / 24 | i << 10` (the `* 0x55555555` exact division), or -1. Two matched
siblings in the same file (func_800CA3F8, findAssetByName) have the same loop. The callers pass four arguments; the
fourth is never read.

The source change, and the measured result before and after (scores, the judge used):

Scores are the app's judge (`fast_judge.py`, the same score as `compile_and_diff`). The saved best was 1317.
- A rewrite in the siblings' style was exact at once, apart from the default copy, which members copied one by one
  gave as `lui` per word (1270). `memcpy(buf, &D_800DD5A0, 11)` (GCC's builtin block move, through one base
  register, signed `lh`/`lb` for the tail) was 0.
- Reduced to edits of the saved best, each one a library step now:
  1. m2c's four copies are one `__builtin_memcpy(sp18, &D, 11)` (`symbol_stack_block_copy`): 1321 -> 166. The
     family made no child on the saved best, whose first copy a search step had split as `temp = M2C_FIELD(...); sp18
     = temp;`. That is on the repair list (1797927040-3f14).
  2. The buffer is 24 bytes, not the copy's 12 (`stack_buffer_frame_fit`): 160.
  3. m2c's `t = p & ((s32) ~((p << 0x18) >> 0x18) >> 0x1F);`, with `t << 0x18` set on both paths into the end clamp's
     join and `>> 0x18` after it, is the byte's own clamp: `if ((s8) p < 0) { p = 0; }` and `i = (s8) p;` at the join
     (decomp-repair rule `narrow_clamp_sign_join`, #4258): 135 with the search's `do { } while (0)` fence still in
     the clamp's arm, 60 without it.
  4. The two parallel word tables read at `off = i * 8` are one record array, `extern struct { s32 m0; s32 m4; } A[];`
     read as `A[i].m0`, `A[i].m4`, and the result's read as `A[i].m0` too (rule `parallel_word_tables_record_array`,
     #4258): 75 (fenced), and 60 -> 0 without the fence.
  5. `one_shot_unwrap` removes the fence: 0.

Failed experiments that would otherwise be repeated:

- The default copy as a 12-byte struct assignment: 600. The four members read through a pointer local: 1270 (cse
  folds the pointer back into each `lui`).
- Edit 3 in parts: the clamp as an `if` with m2c's join kept, 455 (on 160); the join cast alone, 140; a narrow local
  `s8 lo = arg1;` with its own clamp, 140-435. The `s8` parameter and the `s32` parameter with `(s8)` casts both give
  60, so the parameter's type does not matter, only that no copy holds the clamped value.
- Edit 4 in parts: the extern alone, 60; the loop's two reads alone, 500; the record read through a cast,
  `((Row *)&A)[i].m0`, 1040 (the table's address goes into a register: `addiu; addu; lw 0($s0); lw 4($s0)`); one symbol
  with `+ 4` for B, 60; counter-indexed byte offsets without the record, 1673.

What is controlled evidence and what is one function:

One function. The rules were checked on its saved best's states with decomprepair 0.6.1136: one child each on the C
before the edit, none on the matched source or on a rewrite without the shape. The builtin block copy for an 11-byte
default name and the record-array declaration are what the siblings' matched C already suggested.
