---
title: A word local stepped in place and folded away leaves an empty spill slot above the real one (SN GCC 2.7.2 build 0006)
kind: finding
compiler: sn-n64-272-0006 -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: verified
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:

A 233-instruction N64 menu text routine (a loop over 0x34-byte items: set the item's colour bytes, step x and y, call
one of two text routines with 8 or 9 arguments), saved at 3288 under build 0004. A plain rewrite from the target, judged
under `sn-n64-272-0006 -G0 -mips3 -O2`, scored 32 at once. After one type fix every instruction and register was right
and only the frame differed: `addiu $sp, $sp, -0x58` against `-0x60`. The one spilled halfword (`sh $v1, 0x2e($sp)`,
`lhu $t0, 0x2e($sp)`) was already at the target's offset, so the target has a second 8-byte slot **above** it that no
instruction reads or writes.

An unused array or an address-taken local cannot be that slot: those are laid out when the function is expanded, before
the spill slots, and move the spill to `0x36`.

The source change, and the measured result before and after (scores, the judge used):

`fast_judge`, then the app's exact compiler trial:

| edit | score |
| --- | --- |
| plain rewrite: `it = c->it;` set once before the timer code, every access `it[i].field`, `for (i = 0; i < c->n; i++)`, `s32` x accumulator | 32 |
| the x accumulator `s16` (fixes `addu $a2, $s4, $v0`, which came out as `addu $a2, $v0, $s4`) | 22 |
| `y = c->y;` as `fixedY = c->y; fixedY <<= 8; y = fixedY >> 8;`, `s32 fixedY` declared after the spilled local | 0 |

The slot is the word's. combine folds the round trip into the plain `lhu $s1, 2($s6)`, so none of its instructions are
left, but it still gets a slot, in pseudo-register order: after the spilled local when it is declared after it (or in an
inner block), before it (score 2) when it is declared first. Any step that sets the word from itself and folds away does
it: `<<= 8` then `>> 8`, `<<= 16; >>= 16`, `+= 1; -= 1`, `|= 0x10000`, `+= 0x10000`. The same arithmetic written as one
expression (`v = (v << 16) >> 16`), a mask (`&= 0xFFFF`) or `v = c->y << 16; v >>= 16;` leaves no slot.

decomp-repair rule `halfword_staged_shift_spill_slot` (22 -> 0 here). The shift is scaffolding: the original's own
expression is not known, only that some word was computed in place and folded into the halfword.

Failed experiments that would otherwise be repeated:

- About 1,000 library children and some 1,500 hand variants from 22: types of every field and local, temporaries for every
  subexpression, pointer and byte-offset forms, calls per arm, colour locals. All left the frame at 0x58, or changed
  other rows.
- The forms that leave empty slots under other GCC 2.7.2 builds (a folded table read, the loop's entry compare): this
  build does leave combine's `(use (reg))` for the entry compare and for the sign-extended field, but neither gets a slot.
- The fold at the other halfword reads (the item's x and y inside the loop, the loop test, the selected index): no slot,
  or other rows changed.
- 40 other compiler flags, and build 0004 with `-mcpu=VR4300` (the same 22).

What is controlled evidence and what is one function:

The verified match is one function. That the slot appears for the in-place forms and not for the one-expression forms was
measured on 32 variants of it and seen in one small leaf function (`lh $v0, 0x1c($a0)` in an 8-byte frame). Why the
reference count survives (combine not clearing a register whose own set reads it) is a hypothesis from the dumps and
from GCC's published combine.c, not from this build's source.
