---
title: GCC 2.7.2 block-local folded reuse, counter-indexed cursors, guard-load holders and pointer re-sets
kind: finding
compiler: SN64 GCC 2.7.2 (sn-n64-272-0001) -O2 -mips3 -G0
evidence: controlled
date: 2026-12-12
---

What the function (or case) looked like and the exact compiler and flags:

A 1,016-instruction N64 menu-drawing function (a scrolling icon row, three title groups, four button-sequence
checks), SN64 GCC 2.7.2 `-G0 -mips3 -O2 -mgas -meb -mhard-float`, ROM-mode judge (fast_judge, then `setup.py try`,
which the app records). The saved best was 657.

The source change, and the measured result before and after (scores, the judge used):

Five steps, each of them now a decomp-repair family (Rust, `REPAIR` declared):

1. 657 -> 582, `update_chain_block_local`: a function-wide loop counter `k` was reused by a later block for a short
   value that crosses three calls (`k = frame / 2; k += 2; k &= 3;`). Written as that block's own local, set in one
   expression (`s32 kk = (frame / 2 + 2) & 3;`), it is a new pseudo that local-alloc gives a callee-saved register, and
   the dying `frame / 2` temporaries (expand_divmod's `srl 31`, `addu`, `sra`) tie to it as the target's registers
   show. The block-local alone, keeping the three statements, scored 702: the one initialiser matters as much as the
   scope.
2. 582 -> 557, `offset_cursor_counter_index`: an icon loop read x and y through `u8 *` byte-offset cursors stepped
   beside the counter. Indexed off the counter into the array itself (`((s16 *)&tbl)[i * 4 / 2]`, sizes spelled with
   `sizeof`), loop.c makes the target's two address givs. Through the byte-pointer local (`*(s16 *)(b + i * 4)`) it
   scored 5,341: the base must be the array, not a pointer local.
3. 557 -> 347, `guard_load_free_local`: `if (tbl[row][0].id != 0) f(..., tbl[row][0].id, ...)` read once into the
   function's `y` (dead there, set again before its next read). Which free local holds it matters: a fresh block-local
   scored 712, two other free locals 712 and 832.
4. 347 -> 337, `update_chain_fold`: `y = load; y += 0x34;` folded into `y = load + 0x34;` (after step 2 split nothing
   else).
5. 337 -> 222, `pointer_local_reassign`: the target recomputes `addu v0, s0, v1` before a title group's second load.
   Setting the base pointer again (`tbl = (u8 *)&tbl_base + 2;`) at the head of that group's `if` block makes it a new
   value with no sum CSE can reuse. Setting it again in the next group too scored 357: there the re-set value dies
   after the call, CSE folds the constant into the address and the load becomes absolute (`lui at, %hi(sym+6)`).

What still differs at 222 (not solved): the target's frame is 0xd8 to our 0xb8 (eight unused 8-byte slots at
0x70..0xac to our four; the four we have are pseudos that only combine's `(use)` from distribute_notes references), the
operand order of the title adds (`addu v0, s0, off` in the target, `off, s0` here), and the last group's recompute.

Failed experiments that would otherwise be repeated:

- Operand order of `base + off`: expand_expr's `both_summands` puts a MULT first ("Put a constant term last and put a
  multiplication first"), so `tbl + row * 12` expands as `(plus (mult) tbl)`; writing the offset as a shift
  (`((row * 3) << 2)`) keeps `(plus tbl off)` through cse1, but cse2 (which ignores the `do { } while (0)` loop notes
  that hide `tbl` from cse1) knows `tbl` is a constant and fold_rtx swaps it second. Every spelling tried (`[-1]`, an
  integer cast, `&tbl[...] - 2`, `- 2` outside) scored the same 222.
- `D_tbl[res - 1].mX` instead of `res -= 1` in the tail, hoping for more `(use)` pseudos (frame): 332, worse.
- The loop step order (`i--, xo -= 4, yo -= 4` against `xo -= 4, i--, ...`) moved 582 to 567 but the indexed form
  (step 2) beats every order.

What is controlled evidence and what is one function:

Each step is controlled on this function: the family applied to the previous best reproduces the measured child
(steps 1, 2, 4 checked with the family's own output through fast_judge; 3 and 5 by the same edit by hand). The
mechanisms named (local-alloc tying dying temporaries to a call-crossing block-local, loop.c givs from an array
index, CSE recompute after a pointer re-set) are read from the pass dumps (`passes.py --save`) of this function only.
