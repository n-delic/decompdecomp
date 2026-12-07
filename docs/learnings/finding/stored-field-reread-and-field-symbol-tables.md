---
title: stored field reread and field symbol tables
kind: finding
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: observation
date: 2026-12-07
---

What the function (or case) looked like and the exact compiler and flags:

An N64 race-car task body (790 instructions, overlay raw slot, KMC GCC 2.7.2 -G0 -mips3 -mgp32 -mfp32 -O2 -g): a
waypoint-steering loop with five spilled loop invariants, float tables read as `lui $at, %hi(sym+0x30); addu $at,
$at, $idx; lwc1 %lo(sym+0x30)($at)`, and a finish loop that copies a position and places a shadow from it.

The source change, and the measured result before and after (scores, the judge used):

Fast judge, the function's own profile:
- m2c draft 34999 -> a hand rewrite with record types 12964.
- Tables whose relocation is `otherSymbol+0x30` (data that the symbol map attributes to the end of a function)
  written as `extern Row D_801234C0[]` at the table's own address, instead of `((Row *)((u8 *)&otherSymbol + 0x30))`:
  12964 -> 4147. The cast base is materialised once (`lui/addiu`) and indexed; only an array symbol gives the
  per-access `%hi(sym+off)`/`%lo` pair.
- A callee declared `u16` index but the caller passes a full `lw` word (no `andi`): declare the parameter `s32` in
  the caller's prototype: 4147 -> 3447.
- A reused index read once into a `u8` local (`point = *path; tbl[point].x/.y/.z`): 3447 -> ~2600; a `bnel` with the
  store as fallthrough means `if (x == 6) store; else call();` (not `!=`).
- `t = tbl[i]; o->kind = K; o->e4 = t; o->e0 = t;` instead of `o->kind = K; o->e0 = o->e4 = tbl[i];`: the float load
  is scheduled before the byte store. -180.
- A value that reads a field just stored (`p->x = D.x; ... q->a = p->x + 51.2f + g;`) computed into a temp on the
  line after the store: 1667 -> 917. Now the decomp-repair family `stored_field_reread_temp`.
- In the per-frame tail, `shadow->x = ...; shadow->y = 140.8f;` (x first) 917 -> 857.

Failed experiments that would otherwise be repeated:

- Spill-slot order of two hoisted invariants (`idx*2` for a u16 counter array, `idx*8` for a record table) stays
  swapped (BC/C4): pointer to the counter taken early (worse, 1665-2352), `+= 1`, raw byte offset, `s32 [][2]`
  table: all unchanged. `idx` as s32/u32: 7418.
- The countdown decrement before a call is scheduled ahead of the argument loads in ours, after them in the target:
  `-= 1`, `!countdown`, `spawned != 0`, comma operator in an argument: unchanged; `s16` counter: 2168.
- prove_chain --families all (400 judged) found nothing from 917.

What is controlled evidence and what is one function:

One function. The table-symbol and prototype-width findings are general GCC behaviour; the stored-field temp is
one observation, reproduced by the new family on the same source (1607 -> 857).
