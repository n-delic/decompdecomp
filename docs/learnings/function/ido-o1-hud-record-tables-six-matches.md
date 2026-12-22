---
title: IDO -O1 HUD record tables, six matches (row subscripts, case relabels, chain splits, a trailing break)
kind: function
compiler: IDO 5.3 / 7.1 -g3 -O1 -mips1
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

Six N64 HUD routines of one racing game (1413 to 1534 instructions each), all built `-g3 -O1 -mips1 -G 0 -non_shared
-Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`. Three need ido-5.3 (records copied word by word through `$at`), two
match under 5.3 and 7.1 alike, one only under ido-7.1. They fill 0x2C-byte text-block records (`f32` x at 0xC, y at
0x10, `u8` r/g/b at 0x20..0x22) in overlay tables and pass them to the draw call; three have `jr` jump tables. Each
function's saved best was 137821 to 190188 (fitted to the old `-O2 -mips2` profile); every one ended at 0, set per
function with an exact `compiler_experiments` trial and `suggest`.

The source change, and the measured result before and after (scores, the judge used):

All scores are the app's judge (`fast_judge.py`).
- Table bases: write every table base the `.s` names as its own symbol (`extern u8 D_8017CD84[];`), not
  `func_X + 0x1B8`: a symbol plus a constant folds into the load's offset (`lwc1 $f4, 0x1c4($t8)` against the target's
  `0xc($t8)` off `%lo(D_8017CD84)`). One function: 55575 -> 10175. Halfword checks of the next record's word use the
  symbol of that word (`*(s32 *) (D_8017CD8C + i * 0x2C)`), which gives `lui; addu; lw %lo(sym)`.
- Loops tested at the top with a `b` back are `for (;;) { if (x == 0) break; ...; i++; }`; IDO -O1 rotates `while`.
  10175 -> 1 (the 1 was jump-table data).
- Jump tables: the judge lists "Linked jump-table differences (case | target | compiled)". Relabel the cases by that
  map: one function's arms were cases 2,3,4,5,0,1 in source order (1 -> 0), another's case 8 shared case 1's body
  (`case 1: case 8:`, 1 -> 0). linked_switch_labels does this from the same data.
- A byte pointer plus a scaled index (`sp2C + i * 0x6C`) is added product first; the target added the base first.
  `((u8 (*)[0x6C]) sp2C)[i]` or a 0x6C-byte struct pointer's subscript put the base first (3735 -> 240 -> 0). The library's
  byte_row_product_subscript_base_first rule already makes this child from m2c's form.
- `F74 + F54 * 3` as an index came out `addu idx, F74`; `F54 * 3 + F74` matched the target's operand order.
- `arg0 + F74 * 0x14 + 0x10C8` (one multiply by 0x14) against the target's `(F74 * 5) << 2` in a new register:
  `&((struct { u8 pad[0x10C8]; s32 a[1]; } *) arg0)->a[F74 * 5]` (base first, two-step scale): 50 -> 0.
  `(s32 *) arg0 + F74 * 5 + 0x432` gave the scale but put the product first (50).
- A `switch` with no `default:` whose last case ends in `break;`: the target had `b next; nop` after the last arm.
  `default: break;` restores the branch (405 -> 205; 200 -> 0 alone on the final source). Queued as a repair
  (repair list 1797956534-ceb1): a rule cannot tell a switch's last `break` from one in a nested `if`.
- `a = b = 0x80800B;` into two record words: the chain reloads the value (`lw` from the first target); two statements
  (`b = K; a = K;`) copy the literal's register (`move`): 1730 -> 0. chained_store_repeat_value now offers it
  (decomp-repair #4455).
- Byte table read with `lb`: the table is `s8 T[][5]`, not `u8` (`lbu`).
- Two sibling functions differed only in their tables, one record's y (164 against 168) and which arm had the
  "selected" colour test; the first's matched source, edited, matched the second at once.

Failed experiments that would otherwise be repeated:

- `M2C_FIELD(sp2C + i * 16, s16 *, 0xFA0)`, `(i * 16 + sp2C)`, `&sp2C[i]` (struct pointer) and `sp2C + i` all add
  the product first under IDO -O1; only an array-row subscript (`((u8 (*)[16]) sp2C)[i]`) or a struct element read
  puts the base first.
- In the ido-5.3 functions the grouping of statements on lines decided rows: `x = a; y = b; hud(r);` on one line
  against three lines moved 2500 -> 1110 -> 150 -> 0 over four such groupings; the ido-7.1 matches needed none.

What is controlled evidence and what is one function:

Every result is verified (byte-identical in the app, recorded matched). The operand-order and `default: break;`
results are single-edit, controlled within each function (undoing them restores the stated score); how far they hold
beyond these six functions is not tested.
