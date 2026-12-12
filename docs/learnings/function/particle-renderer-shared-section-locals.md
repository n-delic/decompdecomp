---
title: A particle renderer's locals shared across its three loops, and a member array read through its decayed element (1115 -> 0)
kind: function
compiler: SN64 GCC 2.7.2 (sn-n64-272-0001) -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: verified
date: 2026-12-12
---

What the function (or case) looked like and the exact compiler and flags:

A 643-instruction N64 particle renderer (SN64 GCC 2.7.2, `-G0 -mips3 -O2 -mgas -meb -mhard-float`) in three sections:
a loop over 64 particles that projects each one, picks its texture tile and colour and writes four vertices and a
sort record `{ s16 tpage; s16 clut; Vtx *vtx; }`; a selection sort of the records; and a loop that loads each texture
once and emits the display list. Several agents had left it at 1115 after hours: the remaining rows were a texture
page held in the stack (`lhu $t5, 0x296($sp)` reloaded twice, the "page-stack-spill") and about sixty register rows
in which nearly every value of the texture block sat one register below the target's.

The source change, and the measured result before and after (scores, the judge used, fast_judge = the app's judge):

1. The texture block written the way a matched neighbour in the same file writes it: `u16 u0..v3`,
   `u0 = u2 = uv.u; v0 = v1 = uv.v; u1 = u3 = uv.u + tex->w; v2 = v3 = uv.v + tex->h;`,
   `tpage = ((s16)v1 & 0xC0) / 16 + ((s16)u2 & 0xC0) / 64;`, eight `x = (x & 0x3F) * 16;`, `id = tex->id;` read
   before the uv stores, `if (tex->clut != 0) clut = tex->clut; else clut = tpage + id * 16;`,
   `rec.a = tpage + id * 16; rec.b = clut;`. Alone 2175 (worse), but the load order, the copies CSE makes of
   `u0 = u2` and the double sign extension of `id` are now the target's.
2. **The section locals shared**: the texture block's `tpage` and `clut` written as the function-level `ta`/`tb` the
   sort and the display-list loop use, and the sort's swap pointer and the display-list loop's vertex pointer as one
   function-level `PVtx *`. 2175 -> 215 (with the vertex pointer; 190 without it). Evidence in the target before any compile: the sort's swap temporary is
   `$s3`, a callee-saved register in a loop without calls, which only a pseudo also live across the display-list
   loop's `jal` gets; and the sort temporaries `$t0`/`$a3` are the texture block's tpage/clut registers.
   Merging only `tpage` gives 1340; both, 190. The library's `block_temp_role_merge` offered neither (the member
   `tex->clut` counted as a read of the local `clut`, and `u16 tpage` was not offered `s16 ta`); since decomp-repair
   #3144 it reaches 2175 -> 1340 -> 190 in two steps. Merging the two vertex pointers as well costs 25 (215). One pseudo
   for several sections changes its reference count and live length, so global.c's priority order (and the spill of
   `id`) followed. sched.c also stops boosting the tpage sum (`birthing_insn_p` needs `reg_n_sets == 1`), so the
   tile computation stays ahead of the uv lines as in the target.
3. `Rec rec[65]` -> `rec[64]` (64 particles): the frame was 8 bytes large. 215 -> 190.
4. The saved best's `do { ... } while (0)` around the whole sort removed: the fence weighted every sort reference by
   one more loop level, so the row cursor outranked `ta`. 190 -> 5. (prove_chain over the library found this step:
   `scope_unwrap`-style families already remove fences.)
5. `tex->uv[frame]` -> `(&tex->uv[0])[frame]` (also `((UV *)(tex + 1))[frame]`, `(tex->uv + frame)[0]`,
   `*(tex->uv + frame)`): 5 -> 0. The last row was `addu $v0, $v0, $a2` (frame * 2 first) for our
   `addu $v0, $a2, $v0`: an ARRAY_REF of a member adds the scaled index to the member's address; pointer arithmetic
   puts the index term first. No library family rewrote it (the app's draft path offered 20 children, none touched
   the member index): decomp-repair `member_array_decay_index` (#3140) now does; `base_offset_member_index` is the reverse.

Scaffolding the match keeps: the saved best's `s32 unused[8]` and `LVec unused2` that size the frame's unused 0x10
and 0x40 areas (probably a matrix and a vector the original declared), and one `do { tb = rec[i].b; } while (0);` in the
display-list loop (removing it moves `tb`'s load first; the original likely read it in another way).

Failed experiments that would otherwise be repeated:

- Respelling the old best's material block (the record's two stores in either order, `page` as u16/s16, the clut
  local's width, a typed uv member): every spelling 1115-1734; four compiled identically. The block was not the cause.
- Eight spellings of the uv address and three widths of `frame` inside the old structure all compiled the same; the
  operand order only moves with the decayed form.
- Moving `id = tex->id` or `tpage` among the uv lines: 2175 at best; the shared locals (step 2) were the cause.

What is controlled evidence and what is one function:

Step 5 is controlled: the four decayed spellings and the member spelling differ only there and give 0 and 5. Steps
2-4 are one function; the reading of the target's sort and display-list registers as one shared local is the
reusable lesson: when a call-free loop's temporary sits in a callee-saved register, look for a later loop with a
call that uses a variable of the same type, and declare one local for both.
