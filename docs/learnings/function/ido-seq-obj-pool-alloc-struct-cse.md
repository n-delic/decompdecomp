---
title: IDO 7.1 pool allocator: struct-typed pool pointer plus non-zero-offset gPoolConfig field frees $a2 delay slot
kind: function
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: observation
date: 2026-12-21
---

A 34-instruction N64 sequence-object pool allocator (`func_8021E104` in `aero-fighters-assaul`, saved best 335) that
scans `gRecordPool24` (stride `0x18`) up to `gPoolConfig.nseqobjs` (`gSeqObjCapacity`, `0x80280BF6` = `gPoolConfig + 0x36`),
sets `active = 1` (`+1`) and `field0 = 1` (`+0`) on the first free slot and returns its index, or calls
`func_80231C58(i, sSeqNObjsLabel, &gPoolConfig.nseqobjs)` and returns `0xFF`.

Source changes and measured scores (ido-7.1 `-O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`):

- Saved best (`__base_D_8025C600 = &gRecordPool24`, `M2C_FIELD` goto loop, standalone `extern u16 gSeqObjCapacity;`): **335**.
- Typed `extern SeqObj *gRecordPool24;` (`0x18`-byte struct with `u8 field0; u8 active; u8 pad[0x16];`) and natural
  `for (i = 0; i < gSeqObjCapacity; i++)` loop setting `gRecordPool24[i].active = 1; gRecordPool24[i].field0 = 1;`
  (still standalone `extern u16 gSeqObjCapacity;`): **615**. All in-loop loads/stores—including IDO's reload of
  `gRecordPool24` into `$t7` after the `u8` store `sb $a2, 1($v1)` and `addu $t8, $t7, $a1`—matched, leaving only two
  coupled diffs:
  1. IDO CSE'd `&gSeqObjCapacity` into `$a2` at entry (`lui $a2; addiu $a2; lhu $v0, ($a2)`) instead of direct
     `lui $v0; lhu $v0, %lo(...)($v0)` + late `lui $a2; addiu $a2` at the call.
  2. Keeping `$a2` live across the loop prevented IDO from placing `addiu $a2, $zero, 1` in the `bnez $t6` delay slot,
     turning `bnez $t6` into `bnel $t6` with `addiu $a0, $a0, 1` in the slot.
- Replacing standalone `gSeqObjCapacity` with `gPoolConfig.nseqobjs` (`u8 pad[0x36]; u16 nseqobjs;`) and
  `&gPoolConfig.nseqobjs` in the tail call: **615 -> 0** (byte-identical, 34 instructions).

Controlled and one-function evidence: one function (`func_8021E104`), reproducing the same IDO 7.1 non-zero-offset
struct-member CSE avoidance seen on `func_80233CE8` (`docs/learnings/function/ido-scalar-addr-offset-struct-cse.md`).

Permuter note: `scalar_addr_offset_struct` (`RetroReversing/decomp-repair#3632`) already implements the non-zero-offset
struct rewrite for address-named `D_XXXXXXXX` globals, but could not fire here because `gSeqObjCapacity` was already
renamed from `D_80280BF6` (a pure-source family has no symbol-table address to derive the enclosing struct offset).
