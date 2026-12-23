---
title: A menu handler's offset byte as its own symbol, and a loop-hoisted volatile byte array (KMC GCC 2.7.2)
kind: function
compiler: KMC GCC 2.7.2 -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags:

A 556-instruction N64 pause-menu handler, KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2`: a loop over the players on a
global counter (`for (G = 0; G < count; G++)`) that compares a controller-slot byte with the active player, then three
compare-tree `switch` statements (a confirm result 0/-1/1, a menu state 1/2/3 read from the byte at `D + 0xA` of a data
record, a selection 3/4/0 and 1/2/3/4), five label rows each choosing a colour (`0x13` or `1`) for a call, and button
tests. m2c's draft and the saved best were 10727; a rewrite typed from the target was 8106 at its first compile.

The source change, and the measured result before and after (scores, the judge used):

Exact judge (`fast_judge.py`, the app's judge-worker), each step on the one before; the app recorded 0.

| edit | score |
| --- | --- |
| typed rewrite from the target: `switch`es for the compare trees, cases in the target's block order, `return` in the arms that leave | 10727 -> 8106 |
| each colour as two calls, `if (G == k) { f(0x13); } else { f(1); }`, not `v = 1; if (G == k) { v = 0x13; } f(v);` (jump's store-flag makes the latter `sltiu; negu; andi; ori`) | -> 3238 |
| the 8-byte copy as two word copies through `(s32 *)` casts, not a record assignment | -> 1055 |
| the slot array declared as the matched main thread declares it, `extern volatile s8 contSlot[4];` | -> 655 |
| the menu-state byte as its own symbol, `extern s8 D_80020ACA;`, not `*((s8 *) &D_80020AC0 + 0xA)` or a record member | -> 0 |

Why the last two (read in the cc1 dumps):
- `(s8) G[i]` of a `u8` array expands to one `lb`; the target's `lbu; sll 24; sra 24` only comes from a volatile
  read, which combine never merges into the sign extension. The loop keeps the array's address in `$s3`, so the load
  is `addu; lbu 0x0($v0)` with no `%lo(G)` on it, and decomp-repair's `byte_extern_sign_extend_volatile` never fired
  (its guard wanted `lbu $r, %lo(G)(..)`). decomp-repair #4764 adds a site for the hoisted base: from the match with
  the plain declaration, 400 -> 0 alone. `((volatile s8 *) G)[i]` is also exact.
- A record member or `(s8 *) &D + K` of a global expands with `sym + K` copied to a pseudo first (rtl dump: `set (reg)
  (const (plus (symbol_ref) 10))` then `mem (reg)`); with the switch's read and the arms' stores in one extended
  block, cse gives every store the read's pseudo, which then lives across the calls in `$s0` (`addiu $s0, ..; lb $v1,
  ($s0); .. sb $v0, ($s0)`). A plain symbol is a legitimate address and stays `lui; lb %lo` and `lui $at; sb %lo`.
  A local for the switch index changes nothing. decomp-repair `offset_symbol_split` makes this step (655 -> 0).
- An 8-byte record copy goes through `movstrsi` (MIPS `MOVE_RATIO` is 2), whose two address pseudos are each used
  once; loop.c substitutes a single-use pseudo set to a constant back into its use in a loop with calls, so the
  target's `lw 0($s0); lw 4($s0); sw 0($s1); sw 4($s1)` with both addresses hoisted came only from the word copies.

Failed experiments that would otherwise be repeated:

- The record copy `D = S;` and through record pointers: 8228 (no change); word copies: 5905 alone.
- `(s8) (G[i] & 0xFF)`, `(s8) *(s32 *) (G + i)`: identical to `(s8) G[i]` (`lb`).
- `s8 state = D.state; switch (state)`: no change while the byte is a member.

What is controlled evidence and what is one function:

Each row is one function, judged exactly; the `volatile` and offset-symbol steps were also checked alone from the
matched source (400 -> 0, 655 -> 0). The colour selections were checked with the library: `defaulted_argument_call_arms`
writes them, one site a step (4850 -> 0 in five steps when named; under `--families all` the 400-variant cap stopped it
at 1955, a request on the repair list asks for a combined child).
