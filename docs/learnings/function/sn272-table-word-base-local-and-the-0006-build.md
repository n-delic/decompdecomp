---
title: An indexed table word at a constant offset wants its base in a local, judged under build 0006 (440 to 0)
kind: function
compiler: SN GCC 2.7.2 (sn-n64-272-0006) -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: controlled
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:

A 60-instruction N64 menu callback: return while a state bit is set, read the active slot's flags word (`table + index
* 4 + 0x28`), then one of two sound calls and flag updates. The project default is `sn-n64-272-0004` with the flags
above; the saved best there was 440 and held three fences around `ent = table; ent += index; ent[10]`.

The target builds the table's address (`lui $v1`) before the index's `lui; lh`, adds the scaled index and loads with
`0x28` on the load: `sll $v0,2; addu $v0,$v0,$v1; lw $v1,0x28($v0)`.

The source change, and the measured result before and after (isolated judge; the last one also the app's trial):

| source | 0004 | 0006 |
| --- | --- | --- |
| saved best (fences, a snapshot local for the flags) | 440 | not measured |
| m2c's draft | 1735 | 990 |
| draft, `0x3F800000` arguments as `1.0f` with an `f32` parameter | not measured | 750 |
| the same, and the table's address in a byte pointer local set first | not measured | 0 |
| plain C: `T.flags[i]` of a record (or a byte base local), `G \|= 0xE;` then `G \|= 0x60;` / `G \|= 0x20;` | 830 | 0 |

- `(i * 4) + (s8 *) &T + 0x28` in one expression folds to `%lo(T+0x28)` with the index loaded first (600). So do
  `((s32 *) &T)[i + 10]` and a cast of `T + 0x28` (identical instructions).
- `b = &T[i]; b[10]` in 0006 gives the base and the index each other's registers (240).
- A flag word updated twice, `G |= 0xE; if (c) { G |= 0x60; ... } else { G |= 0x20; ... }`, compiles to one load and
  `ori` of `0xE`, `0x6E`, `0x2E`: cse folds the second update from the value just stored. m2c's snapshot local gives
  the same bytes.

The repair: decomp-repair rule `indexed_word_table_base_local` (the base local and m2c's doubled index scale together),
then `float_argument_prototype` for the float arguments: draft 990 -> 240 -> 0. Without the rule a chain over every
family stops at 125 (400 variants judged), and `symbol_address_local` plus `float_argument_prototype` at 150.

Failed experiments that would otherwise be repeated:

Everything under 0004: 610 to 1580 over several sessions for about a dozen spellings of the base and the arms. The exact
C scores 830 there, worse than the fenced best, so a score under the default build says nothing here: judge plain C
under 0006 first.

What is controlled evidence and what is one function:

One function; each table row changes one thing. Why 0004 orders the base after the index is not known (SN's source is
not public).
