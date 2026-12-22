---
title: A racer-slot setup with volatile halfword bounds, a loop guard on the bound's sign and a pointer set in the sibling loop (KMC GCC 2.7.2 -O2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: controlled
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 173-instruction N64 leaf (gcc-2.7.2-kmc `-G0 -mips3 -mgp32 -mfp32 -O2`) of a racing game, three loops: one over the
racer count that clears and fills fields of 0x8B4-byte racer records and 0x2C8-byte result records, one from the count to
8, and one over a slot list that sorts slot numbers into three `s16` lists through post-incremented `s16` counters. It
has a 16-byte frame and saves no register. The m2c draft scored 6420. The globals the draft named apart
(`gSceneSlots`, `D_8012C01E`, `D_8012C020`) are fields 0x838, 0x83E and 0x840 of the racer record array, and three
7-byte-stride byte globals are columns of one `u8 [][7]` table.

The source change, and the measured result before and after (scores, the judge used):

All scores from the app's judge (`fast_judge`), the last confirmed by `compile_and_diff` (matched).

| step | edit | score |
| --- | --- | --- |
| 0 | m2c draft | 6420 |
| 1 | typed rewrite: record arrays, `u8 [][7]` table, `s32` loop counters (the target never sign-extends them) | 2662 |
| 2 | the racer count `extern volatile` (`lhu; sll 16; sra 16` at each test: combine never merges a volatile load into the extension, so a plain `s16` gives `lh`) | 1547 |
| 3 | `D_80141112` volatile: `D_80134804 = D_80141112 = 0;` then stores 0 and reads it back (`sh $zero; lhu`) | 772 |
| 4 | the third loop's bound read from the global in the condition, not copied to a local first (loop hoists the load and keeps the copy `addu $t0, $v1, $zero`) | 652 |
| 5 | the third loop counts with the first loops' `i` | 617 |
| 6 | the third loop as `i = 0; if (G > 0) { do { ..; i++; } while (i < G); }`: frame 0x18 -> 0x10 | 615 |
| 7 | `D_80134804` volatile: the first arm's element store stays in its `j`'s delay slot instead of being cross-jumped into the other arm's identical store | 305 |
| 8 | the second loop's stores in the order `empty`, `kind`, `active` | 175 |
| 9 | the second loop also sets the result-record pointer (`rec = &R[i];`, never read there), as the first loop's setup does | 60 |
| 10 | the first loop's setup in the same order: `r = ..; rec = ..; r->empty = ..; r->kind = 0; r->active = ..;` | 0 |

Step 9: the first loop copies both strength-reduced pointers into registers of their own each pass (`addu $a2, $t2,
$zero`, `addu $a3, $t3, $zero`). The state pointer was set in the second loop too, so it lived past the first loop and
kept its copy; the record pointer ended in the first loop, its giv was replaceable (loop dump) and its copy went. With
the assignment in the second loop its copy stays (why cse drops it otherwise, make_regs_eqv keeping the longer-lived
register, is a reading of cse.c: hypothesis).

Library: decomp-repair #4655 adds `counted_loop_bound_sign_guard` (step 6) and `sibling_loop_pointer_setup` (step 9)
and extends `byte_extern_sign_extend_volatile` to halfwords (step 2). Main already had step 3
(`extern_step_volatile_readback`), step 5 (`disjoint_local_merge`), step 7 (`branch_slot_load_extern_volatile`) and
step 10 (`store_value_before_stores`). Step 4 is on the repair list (widen `loop_global_bound_member_store`).

Failed experiments that would otherwise be repeated:

- `u16` count with `(s16)` casts: `lh` (combine folds it); only `volatile` keeps `lhu; sll; sra` (`volatile u16` with the
  casts and `volatile s16` without them score the same).
- `if (c) { kind = 1; } else { kind = 2; }` for `c ? 1 : 2`: 1322 (617 with the conditional); a `s8 k` local for it: no change.
- Removing the post-increments from the subscripts (`B[n] = s; n++;`) or turning the third loop's `if` round: all worse.
- The library's counted_for_guarded_do writes the guard `if (i < G)`: still 617 (the slot stays). A `RacerRec *rec =
  R;` initializer makes the giv non-replaceable in the loop dump but the copy still goes: 175.
- A pointer local in the third loop (`r = &S[s]; r->kind`): 1250; the target reads `S[s].kind` through `%lo(S+0x840)`.

What is controlled evidence and what is one function:

Controlled (six one-loop leaves, same flags, `s8` and `s16` bounds): a `for (i = 0; i < G; i++)` over a bound read from
memory, and the guarded do-while with `if (i < G)`, leave an unused 8-byte stack slot (`addiu $sp, $sp, -8` in a leaf
that saves nothing); with `if (G > 0)` there is none. A `for` with a constant bound leaves none. An `if`/`else` in a
loop body can add another slot. The other steps are this one function.
