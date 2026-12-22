---
title: A narrow count's folded extension leaves an 8-byte slot: the call buffer was 8 smaller (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

## Symptom

A 60-instruction N64 table-append routine: it reads an `s16` row count, and when the table is full formats a message
into a stack buffer (`addiu $a0, $sp, 0x10`, an sprintf-style call) and reports it; otherwise it fills the row at the
old count (one `s16`, three truncated floats, a square), stores the count plus one between the second and third float,
and clears a byte of the row at the new count. The saved best stood at 905 (it wrote the last two fields at the new
count, which the target does not). The target keeps the loaded count in `$v1` for the row index and a copy in `$a3`
(`addu $a3, $v1, $zero` in the test's delay slot) for the increment, and its frame is 0x58 with `$ra` at 0x50.

## Source change and measured result

```c
/* 4: every instruction right, the frame 0x60 (ra at 0x58) */
s16 n = D_8016D182;

if (n + 1 >= 20) {
    char buf[0x40];
    sprintfFormat(buf, &D_800D85D0, 20);
    applyRowValue(0xA0, 0xA0, 3, buf);
    return;
}
D_800F8C18[n].m0 = arg0;
D_800F8C18[n].m4 = arg1[0];
D_800F8C18[n].m8 = arg1[1];
D_8016D182 = n + 1;
D_800F8C18[n].mC = arg1[2];
D_800F8C18[n].m10 = arg2 * arg2;
D_800F8C18[D_8016D182].m14 = 0;

/* 0: the buffer 8 bytes smaller */
    char buf[0x38];
```

Isolated judge (`fast_judge.py`), confirmed by the app's `compile_and_diff` (matched, byte-identical):
- `buf[0x40]` 4, `buf[0x3C]` 4, `buf[0x30]` 4; `buf[0x38]`, `buf[0x34]` and `buf[50]` 0.
- `s32 n` instead of `s16 n`: 605 (cse shares `n + 1` between the test and the store, so there is no `$a3` copy).

Why (read from `passes.py --save`'s `-da` dumps; a hypothesis about the mechanism, not checked in the compiler's
source): the `s16` local is loaded as an HI pseudo and extended for `n + 1` with an `sll`/`sra` pair; combine folds the
load and both shifts into one `lh` (`extendhisi2_internal`). The pseudo of the deleted `sll` keeps its reference
count: `.lreg` lists it `used 2 times ... dies in 0 places; ST_REGS or none`, `.greg` gives it no register, and reload
gives it an 8-byte stack slot nothing reads. Every spelling that extends a freshly loaded `s16` local this way showed
the same 8 bytes (`n` loaded after the test, the global read again for the rows, `D_8016D182++`, `+= 1`,
`(s16)(n + 1)`); spellings without the local had the right frame but not the `$a3` copy. So the original's frame is its
buffer plus that slot, and a buffer sized to the whole area between the argument space and `$ra` is 8 too many.

## Library

- `stack_buffer_frame_fit` sizes a buffer to that whole area and only takes m2c's `spXX` arrays, so it never offers
  the smaller one. `prove_chain --families all` from the 4: no child of 352 improved.
- decomp-repair rule `call_buffer_stale_slot_trim` (#4229) offers a byte buffer passed to a call, where the target
  passes `$sp + 0x10`, as `[N - 8]`: from the 4 its child is 0.
- From an m2c-style draft with the `s16` copy (`temp_v1 = D; temp_a3 = temp_v1; ... D = temp_a3 + 1`, 748) the library
  already reaches the structure (`copy_back_set` 748 -> 4, `relay_copy_fold` -> 0 with the buffer right).

## Evidence level

One function, verified in the app. The buffer sizes and the `s16`/`s32` comparison are controlled (one change each,
the rest of the source the same).
