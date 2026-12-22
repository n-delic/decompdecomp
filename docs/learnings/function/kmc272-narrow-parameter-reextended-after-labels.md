---
title: An s16 parameter sign-extended again after each label is read directly, not through an s32 copy (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: controlled
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 66-instruction N64 sound-stop helper of a racing game, `f(s16 slot)`, under `gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32
-O2`. It has two blocks of the form `if (shorts[slot] != 0 || floats[slot] != 0.0f) play(mask);` and then clears both
tables. The target copies the raw argument to a saved register (`addu $s0, $a0, $zero` in a branch's delay slot) and
sign-extends it again at the top of every block that follows a label: `sll $v0, $s0, 16` in the `bc1t`'s slot, then
`sra $a0, $v0, 16` after `.L...:`. The final clears share one `sra` for both scaled indexes.

The source change, and the measured result before and after (scores, the judge used):

m2c's `s32 idx = arg0;` copy of the `s16` parameter: 2005 with the app's judge (`fast_judge.py`). That local is a single
SImode pseudo that is extended once, so ours keeps the extended value in `$s0` and never re-extends it. Two edits each
reached 0 alone: reading the parameter directly (the copy deleted, `idx` renamed to `arg0`), or retyping the copy
`s16 idx = arg0;`. Both keep the value as a HImode pseudo, so each use outside the entry's extended basic block is
sign-extended again. The match was submitted with `compile_and_diff` and recorded as 0. The masks
(`(-(idx != 0) & 0x4200) | 0x4000` against `(idx != 0 ? 0x4200 : 0) | 0x4000`) compile the same, so either spelling
works.

The permuter had no step for this: none of the parameter-copy families (`parameter_copy_drop`, `late_param_copy_drop`,
`narrow_parameter_label_copy`, `inline_narrow_param_copy`, `narrow_parameter_wide_copy`, ...) and none of the 584
shipped rules in decomprepair 0.6.1139 made the child. decomp-repair rule `narrow_reextended_word_copy`
(RetroReversing/decomp-repair#4299) now retypes such a copy when the target re-extends a saved register by 16 bits
(`s16`) or by 24 (`s8`).

Failed experiments that would otherwise be repeated:

- A one-member struct passed by value (`typedef struct { s16 v; } T; f(T arg0)`, from `struct_by_value_narrow_param`)
  scored 1955. It moves the frame rows but keeps one extended pseudo, and it changes the signature. Don't build on it.
- The mask computed inside the `if`: 2150. Separate mask locals: 2005, the same as one reused local.

What is controlled evidence and what is one function:

Controlled: on this one function, with nothing else changed, the copy's type alone (`s32` 2005, `s16` 0) decides the
re-extension. The rule that "a word copy of a narrow parameter is the parameter itself whenever the target re-extends a
saved register" comes from this one function. A caller with one sign-extended call does not show the parameter is
`s16` (see kmc272-slot-tree-word-web-and-goto-tail-inline.md). What tells it apart here is the re-extension of the saved
copy after labels.
