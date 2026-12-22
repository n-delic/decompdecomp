---
title: IDO -O2, the SDK's raw cartridge write (EPI_SYNC) from m2c's draft, where one leftover temporary or one uneven cast costs 2880
kind: function
compiler: ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-22
---

What the function looked like: an 86-instruction N64 SDK leaf set to `ido-5.3 -O1 -mips1`, saved best 9365. It waits for the
PI (`lui; ori 0xA4600010; lw; andi 3; bnel`), indexes a table of cartridge handles with the handle's domain byte, and when
the two handles' type bytes differ, compares four timing bytes and writes each one that differs to its register, in one of
two arms. The target keeps values in registers, has `beql`/`bnel` and copies its second parameter (`or $a3, $a1, $zero`):
`-O2 -mips2`. Each register's `lui` goes to a `$tN`, not `$at`, so the stores are to literal addresses, not to externs.
It is the SDK's raw EPI write, and the published macro's shape is right.

The source change, and the measured result (the app's judge, under `-O2 -mips2`):

| C | score |
|---|---|
| saved best (m2c's draft with its temporaries) | 5180 |
| the macro written out over a typed record, plain `u8` fields | 2120 |
| and the record's `type` byte declared `volatile` | 0 |
| an earlier `u8 *` rewrite (`arg0[4] != rec[4]`), kept as "closer attempt" | 2815 |
| its shared tail store written once after the arms, the table looked up again inside the guard, literal volatile stores, `0xA0000000` as a literal | 0 (without the lookup 425; each alone 3550, 2390, 3580, 2750) |
| m2c's own spelling, all of decomp-repair's `ido_epi_sync_domain_guard` in one child | 0 |

What decides it, from undoing one part of the last row:

- m2c's `register char *` address temporary, left for the final store: 2885. Written inside the access: 10, then 0.
- `(s32)` on some of the register stores and not on others: 2880. On all of them, or on none: exact. The compiler then
  has two expressions for one byte.
- One field read as a record member (`((S *) h)->unk_05`) among byte casts: only the `beq` operands turn round (10).
- With plain `u8` record members the type byte is loaded into `$v0` at the end of both arms instead of `$t7` after them, and
  the parameter stays in `$a1`: the 2120. A `volatile` type byte, or byte-pointer reads throughout, prevents it. Which of
  the two the SDK's authors had is not known; the match uses the `volatile` member.
- m2c read the current handle's type as a word (`*(s32 *)(p + 4)`) where the target has `lbu`: a wrong program, so check
  a saved best's load widths against the target before tuning it.

The sibling, the raw EPI read (87 instructions), goes 4570 -> 2125 -> 0 in the isolated judge from its own saved best with
the same rule and then `one_case_default_switch_if_else` (a search had respelled the domain test as a `switch`).

What it teaches about the search: from the saved best the library went 5180 -> 2875 in six steps and stalled, one of them
moving `arg1 |= 0xA0000000` into the guard, which is another program. The steps pay off only together, so they are one rule.

Failed experiments that would otherwise be repeated (2120 every time, on the typed record): the poll as `while ((s = R) & 3)`,
the locals without `register`, `-O3`, IDO 7.1, `PHYS_TO_K1`'s `| 0xA0000000` left in each address, non-volatile stores,
`do { } while (0)` around each update. `-g3` gave 3620.

What is controlled evidence and what is one function: the parts above were undone one at a time on one function; the rule was
then run unchanged on the sibling.
