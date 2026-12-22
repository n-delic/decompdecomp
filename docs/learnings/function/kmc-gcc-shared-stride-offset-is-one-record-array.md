---
title: Separate globals read through one shared i * 0x30 offset are one record array (KMC GCC 2.7.2 -O2)
kind: function
compiler: KMC GCC 2.7.2 -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 118-instruction N64 loop over the players (`for (i = 0; i < playerCount; i++)`), `gcc-2.7.2-kmc -G0 -mips3 -mgp32
-mfp32 -O2`. The target keeps the counter in `$s2` and a second saved register `$s1` stepped `addiu $s1, $s1, 0x30`,
and reads three per-player values as `lui $v0, %hi(SYM); addu $v0, $v0, $s1; lbu/lw %lo(SYM)($v0)` for symbols at
base+1 (a byte), base+0x1C (a pointer); a u16 row at base+0xC is written through a third register `$s3`, stepped 0x30
per player and copied to `$a0` for an inner loop of six (`addiu $a0, $a0, 2`). It also copies a six-byte record twice
(`lwl`/`lwr`, `lb`, `lb`, `swl`/`swr`, `sb`, `sb`), and the conversion loop runs on every path.

The source change, and the measured result before and after (scores, the judge used):

The saved best (6613) declared the values as separate externs indexed `[i]` (stride 1, a wrong program), a
`u16 *out` cursor stepped `out += 24`, `memcpy(d, s, 4); d[4] = s[4]; d[5] = s[5];` for the copies, and an
`out += 24; continue;` that skipped the conversion loop after the copy. Judged with `fast_judge.py` (the app's judge),
the app confirmed 0:

1. the `continue` dropped (the target falls through to the loop): 5551
2. both copies as `*(T *)d = *(T *)s;`, `typedef struct { s8 b[6]; } T;`: 5401 (the first copy alone 6186)
3. stride fixed on the separate externs (`D[i * 0x30]`, `P[i * 12]`): 5355
4. no local for the selector byte (the target reloads it after each byte store, which may alias), `s8 *src`, the
   table a `u16[]` read `T[src[k]]`: 2654
5. one record array at the common base, `typedef struct { u8 pad0; u8 sel; u8 pad2[0xA]; u16 out[8]; void *p;
   u8 pad20[0x10]; } Rec; extern Rec R[];`, read `R[i].sel`, `R[i].p`, cursor kept: 1659
6. the cursor dropped, `R[i].out[k] = ...`: 0

The record array is what makes GCC's loop pass combine the addresses into one giv `i * 0x30` added to each member's
symbol (`$s1`); separate externs each get a pointer giv of their own (an extra saved register, frame 0x40 not 0x38),
and a separate `out` cursor is combined with them (`addiu $s2, $s4, -0xb`).

Failed experiments that would otherwise be repeated:

- `D_800954DC[i * 24 + k]` on the separate extern instead of the record member: 3668.
- The record array with the row as a separate `extern u16 D_800954DC[]` cursor: 1719.

What is controlled evidence and what is one function:

One function, each step judged by the app's judge and the final source confirmed exact by the app. The memcpy-to-record
step is decomp-repair rule `memcpy_word_byte_tail_record_copy` (#4661, its child judged 5401 as by hand); the record
array from the shared offset is a queued module request (repair list 1797974771-7994).
