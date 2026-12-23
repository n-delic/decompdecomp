---
title: A record updated through two names of one pointer, and two flag ORs around a store (GBA, old_agbcc)
kind: function
compiler: old_agbcc -mthumb-interwork -O2
evidence: verified
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags: a 78-instruction GBA Thumb timer and flag
updater, old_agbcc `-mthumb-interwork -O2`. It opens `adds r3, r0, #0; adds r2, r3, #0`: two names of the parameter.
The words and bit tests its guards read go through the second (r2), the decremented byte counter and the flag byte
through the first (r3). The first guard's true arm also reads through r3, which is cse reusing the older name inside one
extended block.

The source change, and the measured result before and after (scores, the judge used): from the saved best (25, five
register rows), two edits: `flags |= 4; word = 0; flags |= 8;` instead of one staged temp, and `void *p = arg0;` for
the reads of the words and the `0x28` bit tests. Alone they score 385 and 485; together 0 (the app's judge).
A clean rewrite with `u32` bit fields for the `0x28` byte also scored 0: `u8` and `int` bit fields gave 2500 and `s32`
800 (old_agbcc masks with `ands` for byte and `int` containers; `u32` ones give the `lsl`/`bge` tests).
Library rule: `thumb_param_guard_reads_second_pointer`.

Failed experiments that would otherwise be repeated: copying only the word reads (85), only the `0x58` word (165), only
the `0x28` byte (305), every access including the counter and flags (385), the tail's `0x20` store too (215).
The library's families (0.6.716, every family, pairs of the best 8) found no child below 25.

What is controlled evidence and what is one function: the edit scores are controlled; the reading of the two pointers
as the game's source is one function.
