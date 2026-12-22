---
title: A NULL-terminated walk of a pointer-table row is a for over T[G][i], and its stack list is 8 bytes smaller than the frame suggests (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 140-instruction N64 menu-list builder of a racing game, `void f(void)`, under `gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32
-O2`. It walks one row of a table of five string pointers per page (`lui $at; addu $at, $at, page * 0x14; lw` for the
entry test, then `$s2` = the table's address, `$s0` stepped by 4 and `$s4` by 1), stops at the first NULL, and copies
each entry into a NULL-terminated pointer list on the stack (`sw $v0, 0x40($s1)`, `$s1` = `$sp + 0x18` stepped by 4)
for a call; when `strcmp` says the entry is a given string, a 64-byte buffer at `$sp + 0x18` is formatted and stored
instead. The entry after the current one (`lw $v0, 4($v1)`) picks a call's constant and guards another call. Frame
0x98: the buffer at 0x18, the list at 0x58, `$s0` saved at 0x78.

The source change, and the measured result before and after (scores, the judge used):

The search's saved best (1997, `fast_judge.py`, the app's judge) was m2c's form: a `char` table read as
`*(s32 *)(base + page * 0x14 + off)` through a search-made `__base_` local, a byte offset `off += 4` beside a counter
`k++`, a guarded `if (T[0] != 0) do { .. } while (T[off] != 0);`, and `s32 sp58[8]`. Written plainly it is
`extern u8 *T[][5];` and `for (i = 0; T[page][i] != NULL; i++) { .. T[page][i + 1] .. list[i] = .. } list[i] = NULL;`:
16, every instruction right but the frame (0xa0 against 0x98). `u8 *list[6]` (five entries and the terminator, which
is what a row of five can need) made it 0; recorded as matched with `compile_and_diff`.

The 8 bytes are not the list's: with `list[8]` the locals end at 0x78 as the target's do, and the frame still has 8
more. `passes.py` shows a pseudo listed `ST_REGS or none` in .lreg that dies nowhere, the same stale reload slot
decomp-repair's `call_buffer_stale_slot_trim` describes for a byte buffer. A draft that sizes the stack array to fill
the space up to the saved registers is therefore 8 bytes (two words) too large. decomp-repair #4301 adds a site to that
rule for word and pointer arrays passed to a call, through a cast or not: its `u8 *list[8 - 2];` child judges 0.

Failed experiments that would otherwise be repeated:

Each loop edit alone, judged against the target: the array size alone on the saved best 1985; the `__base_` local
inlined alone 2282; the typed rewrite with the guarded `do`/`while` kept 921; with the `for` but `off` kept beside `i`
1952; with one counter but raw `char` rows (`*(u8 **)(T + page * 0x14 + i * 4)`) 1371. Chaining the library's children
(every module and every JSON rule of decomp-repair main, best child each step) goes 1997 -> 1574 and stalls; none
rewrites the loop. That rewrite is on the repair list (1797933467-f41b). Declaring the `?:` arguments as locals, and a
standard `int strcmp(const char *, const char *)` prototype, changed nothing about the frame.

What is controlled evidence and what is one function:

One function. The 921/1952/1371 rows say the three loop edits (`for`, one counter, typed rows) only pay off together
here. The stale-slot explanation is the existing rule's hypothesis read from the -da dumps, not checked in the compiler
source.
