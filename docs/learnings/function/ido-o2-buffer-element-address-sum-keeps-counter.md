---
title: IDO -O2 loop over a stack buffer keeps its counter when the element is an address sum
kind: function
compiler: ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

libultra's Game Boy pak status (88 instructions) in an N64 puzzle game whose default profile is `-O1 -mips1`. After 55 attempts
the saved best was 10840 under that default; a searched attempt stood at 1989 under the profile above. `beql`/`bnel` and filled
slots say `-O2 -mips2`. It reads 32 bytes into a stack buffer and ORs them all into a status byte behind a pointer.

- Three bytes OR-ed one by one, then four a pass from 4 to 0x20: IDO unrolled `*status = temp[0]; for (i = 1; i < 32; i++)`.
- The loop is `addu $v0, $a3, $v1; lbu 0($v0) .. 3($v0)` with the counter in `$v1`, and `addiu $a3, $sp, 0x28` sits in
  branch slots on every path: the buffer's address is one value shared by the calls' arguments and the loop.

The source change, and the measured result before and after (scores, the judge used):

`fast_judge.py`, under the profile above, from the library's shape written with a typed record:

| the loop's element | score |
| --- | --- |
| `*status \|= temp[i]` | 1540 |
| `*status \|= *(&temp[0] + i)` | 0 |
| `*status \|= *((u8 *) &temp + i)` | 0 |
| `u8 *p = temp;` (at the top or just before the loop) and `p[i]` | 0 |

From m2c's draft (11692), one rule at a time: the three odd bytes, the last byte and the unrolled loop as one buffer and one loop
66; the staged mask/OR/test as `*p = *p & K; *p |= e; if (!(*p & A))` 12; unread scalars dropped 2; the guard's local, the second
call's and the returned one as one status local 0.

From the searched attempt (1989): the `goto` loop as the same `for` 1612, the callee's extra argument dropped 31, compound stores 12,
unread and split status locals dropped and the byte buffer declared last 2, the `register` copies of the two parameters dropped 0
(each still has a frame word).

Failed experiments that would otherwise be repeated:

- All 1540, same instructions: `temp[i] | *status`, `i != 32`, the locals in the other order, `struct { u8 b[32]; }` with `temp.b[i]`.
- `*status = 0;` and the loop from 0: 2740. A copy of the pointer parameter: 1687.
- `*(&temp[0] + i)` on the searched attempt's own unrolled loop (extra argument dropped too): 432; the loop has to be rolled up too.

What is controlled evidence and what is one function:

The element's spellings are a controlled comparison (only the loop's element changes) on one function. That uopt makes an induction
pointer of a subscripted array but keeps an explicit address sum is a hypothesis from the output, not read in the compiler. The
rewrites are decomp-repair #4436's rules (`accumulated_element_address_sum`, `m2c_frame_bytes_or_unrolled_for`,
`goto_or_bytes_unrolled_for`, `staged_byte_mask_or_tests_compound`, `guard_status_and_result_one_local`,
`register_parameter_copy_macro`).
