---
title: A state reset: trimmed entry, the low byte read through its halfword, and the counter as scratch (19771 -> 0)
kind: function
compiler: SN64 GCC 2.7.2 (sn-n64-272-0001) -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: verified
date: 2026-12-12
---

What the function (or case) looked like and the exact compiler and flags:

A 197-instruction N64 state reset (SN64 GCC 2.7.2, the function's own profile `sn-n64-272-0001 -G0 -mips3 -O2 -mgas
-meb -mhard-float`, unchanged): a `switch` on a mode global that calls one of six overlay routines, then about forty
stores that zero a player record's globals and copy a saved position into two vectors, a call
`f(record, &pos)`, a halfword field of the record set from its own low byte plus `0x1000`, a loop over 64 actors
(stride 0x38) calling a routine for kind `0x16`, a loop over 20 slots (stride 0x30) clearing two fields, a `memset`-like
call and seven more zero stores.

Its saved best was 19771 for months: the function's extent began 7 words early. Those words (`addiu v0,sp,0x48; sw;
j <far label>; addiu v0,sp,0x278; la a0; move a1,s0`) are unreachable leftovers: the previous function ends with its own
`jr ra`, the ROM holds one `jal` to the word after them and no `j`, `jal` or pointer to any of them. The boundary was
trimmed (`decomp boundary ... trim_start --end <entry>`), the 7 words archived, and the body became a function of its own.

The source change, and the measured result before and after (scores, the judge used):

Scores are the app's judge (`fast_judge.py`), confirmed by `compile_and_diff` at 0.

| step | score |
|---|---|
| hand draft from the target on the old (7 words early) extent | 3760 |
| same draft after the boundary trim | 3060 |
| a pointer local `pl = &pos` for the first store (`*pl = saved.x`) and the call's argument: `sw a2, 0(a1)` | |
| and a byte pointer `p = record + 0x22` for the field (`la s0` then `addiu a0, s0, -0x22` for the call) | 2556 |
| loop 1 over a typed record array (`S38 a[]; a[i].kind`): the offset giv `addu at, at, s2` | 2101 |
| loop 2 over a typed record array (`S30 b[]; b[i].f14`, `b[i].f0`): one pointer and one offset | 1621 |
| scratch value held in the loop counter `i` (`merge_integer_lifetimes`) | 1080 |
| the low byte read through its halfword: `i = (*(s16 *)p & 0xFF) + 0x1000;` | 0 |

The last two steps: with `p[1]` the byte's address `p + 1` is folded with `p`'s known value into a constant (a separate
`lui; lbu %lo(record+0x23)`), and with `(*(s16 *)p & 0xFF)` the load's address is `p` itself, kept in its register, and
the masked halfword becomes `lbu $a2, 1($s0)`, as the target has it. The masked read alone took 1621 to 1326; the
counter alone 1621 to 1080; both 0. decomp-repair `halfword_low_byte_read` (RetroReversing/decomp-repair#3146, not yet pinned) offers the masked read (for a byte pointer
also accessed as a halfword at the even offset before the byte), and `prove_chain` then reaches 0 from 1621:
`merge_integer_lifetimes` (1080), `halfword_low_byte_read` (0).

The mechanism is a hypothesis from the pass dumps: cse's `find_best_addr` keeps a register address it could replace by
an equal constant one, `fold_rtx` folds `(plus p 1)` with `p`'s constant into a constant address, and combine
narrows `(and (mem:HI p) 255)` to the byte at `p + 1` on a big-endian target (`make_extraction`).

Failed experiments that would otherwise be repeated:

- The two position copies as `struct { s32 x, y, z; }` assignments (`pos = saved; prev = saved;`): 7200. The block move
  puts every field's address in a register; the target has the first store only through a register.
- `tmp = (u8)*(s16 *)p + 0x1000` and `(*(u16 *)p & 0xFF)` in a scratch local of its own: 1326, the same as `& 0xFF`;
  the extra saved register only goes when the counter holds the value.
- The loops' accesses spelled as byte arithmetic (`*(s16 *)((u8 *)T + i * 0x38)`): no change (2556); a separate byte
  offset stepped beside the counter in loop 1 scored like the typed record (2101), and a pointer plus an offset in loop
  2 was worse (2536) than the typed record (2076).

What is controlled evidence and what is one function:

One function. The library's family was checked on it: from the 1621 state with the counter merge applied (1080), no
child of the 741 the library offered improved (`prove_chain --max-judged 0`), and `halfword_low_byte_read`'s one child
is exact.
