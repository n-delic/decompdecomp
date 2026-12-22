---
title: a text-width loop under KMC GCC 2.7.2 -O2 (fold moves a sum's +1, a parameter stepped in one arm, a goto search loop)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function looked like: a 97-instruction N64 leaf that measures a string's width in the active font. A leading
`0xFF` byte makes the string two bytes per character; each character is looked up in the font's ranges (`first`,
`last`, a glyph array of 8-byte records), an unknown one or an empty glyph falls back to glyph `0x16`, and each glyph adds
`right - left + spacing + 1`. The target's frame is 8 bytes with nothing stored in it, and the flag is tested as
`andi $v0, $t3, 0xff` in the loop test's delay slot.

The source change, and the measured result (the app's judge through `fast_judge.py`, then `compile_and_diff`):
- The saved best was m2c's draft with search scaffolding (`M2C_FIELD`, a `u8 __repair_frame[8]`): 1935. A clean rewrite
  from the target (typed `Font`/`GlyphRange`/`Glyph` records, `while (s[i] != 0 || (wide && s[i + 1] != 0))`, a `u8`
  flag, the character an `s32`) scored 1360, and the 8-byte frame came out by itself with no padding local.
- The empty-glyph retry written as `if (g->valid == 0) goto unknown;` back to the shared `unknown: j = 0; ch = 0x16;`
  (reorg steals the `j = 0` into the branch's slot and aims it past the label; m2c writes that back as a statement
  before the test and a `goto` to the next label): 1360 -> 435. The library's `loop_goto_form` makes the same step.
- The parameter stepped in one arm (`if (*str == 0xFF) { str++; ...}`) as a cursor set in both arms from a renamed
  parameter (`str = text + 1;` / `str = text;`; the target's `move $a1, $a0` then `addiu $a0, $a1, 1` / `move $a0, $a1`):
  435 -> 330. A copy at entry (`entry_parameter_copy`) or a block-local copy with the parameter still the cursor stays at
  435; only the parameter no longer being the cursor gives it.
- The range search as an indexed `for (j = 0; j < font->rangeCount; j++) { r = &font->ranges[j]; ... }`: 85 -> 15
  (`counter_slot_pointer` does it). m2c's goto search with a count temporary and an `n <= 0` guard instead: 1140 in the
  clean source; `for` with `n` as the bound 635; the count read in the test 330.
- The last three rows were `$v0`/`$v1` exchanged between `g->left` and `font->spacing`: the front end's fold turns
  `(font->spacing + 1) + (right - left)` (and every spelling with `+ 1` beside the field) into
  `((right - left) + 1) + spacing`, so the field is a short block-local quantity that ranks below `left` in
  local-alloc. The target adds the 1 to the field (`lb $v0, 6($t1); ...; addiu $v0, $v0, 1`), so the field's quantity
  is tied through the add and outranks `left`. `width += (1 + (g->right - g->left)) + font->spacing;` (decomp-repair
  `reassociate`) and `width += g->right - g->left + (k = font->spacing + 1);` are both exact: 15 -> 0. A separate
  statement `k = font->spacing + 1;` lets the scheduler move the `lb` early (640).

Failed experiments that would otherwise be repeated: a `(s32)` cast around `font->spacing + 1` (fold still moves the
1: 25); `__typeof__`/block-scoped copies of the parameter (435); keeping m2c's `n` temporary as a `for` bound (635);
expression orders of the width sum without hiding the constant (15 to 550).

What is controlled evidence and what is one function: one function. The fold reassociation is visible in the `.rtl`
dump (`plus (reg 165) (const_int 1)` before the add of the field), so the cause is the compiler's, not this source's.
Repairs: the cursor split and the variable-bound counted search are on the repair list (`entry_parameter_copy`
per-arm variant, `counted_search_break_for` with a variable bound); from the source after the cursor split the current
library reaches 0 by itself.
