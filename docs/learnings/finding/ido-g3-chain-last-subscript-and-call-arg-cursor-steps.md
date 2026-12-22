---
title: IDO -g3 -O1 statement shapes from eight matches in one N64 racing game
kind: finding
compiler: IDO 5.3 -g3 -O1 -mips1 (and -O1 -mips2 for a libultra routine)
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

Eight functions of an N64 racing game: menu drawers, a save-data parser, a display-list builder and a
libultra Controller Pak routine. Each was matched under a per-function profile:
`ido-5.3 -g3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`. The Controller Pak
file resize (646 instructions) used `-O1 -mips2`, because its loads are used with no `nop` after them. The app
recorded each one as matched (0).

The source change, and the measured result before and after (scores, the judge used; fast_judge, then the app's
exact trial):

- Chained colour copies `A[(c*K + d)*W] = R[c*K + d].g = R[c*K + d].b;` match only with the last subscript's
  terms exchanged (`R[d + c*K].b`), the other two left as written: 660 -> 0 (304 instructions) and 215 -> 0
  (550 instructions). A chain whose second term is a constant (`c*6 + 2`) matched as written. Rule
  `ido_chain_last_subscript_commute` (decomp-repair #4391).
- A cursor stepped inside a call argument has to be a statement of its own. `memcpy(d, p += 3, 3)` becomes
  `p += 3;` on the line before (1950 -> 140), and `f(x, ++p)` becomes `p++; f(x, p);` on one line
  (140 -> 60). `G = *p++ & 0xF;` becomes `G = *p & 0xF;` then `p++;` (60 -> 0). Rule
  `ido_call_arg_cursor_step_split` covers the first two (decomp-repair #4391).
- `%hi(G+K)` with base-register addressing (`addiu tX, %lo(G+K); sb 0x22(tX)`) needs the address as its own
  symbol, declared as an array of records and accessed as `D_addr[0].m22`. A scalar extern gives direct `%lo`
  addressing (7000 -> 240). Writing `X[0].m22 = 0xFF; X[0].m20 = X[0].m21 = X[0].m22;` on one line lets -g3
  schedule across the two statements (240 -> 0).
- Byte tables at `base[idx + K]`, with K values a fixed stride apart, need a record of arrays
  (`((Obj *) p)->tbl[k][idx]`) to get the target's `addu` operand order (250 -> 215). Queued on the repair list.
- In a 521-instruction display-list builder, a `register` local used only to hold a `?:` result took a frame
  home of its own. Writing the `?:` where it is used removed it (102 -> 87). The order of a cursor's
  `arg0++; sp64++;` steps mattered (67 -> 22).
- Controller Pak resize under -O1 -mips2: the compare orientations `need > decleared`,
  `need > free_bytes / 256` and `file_size_in_pages > count` fix the `slt` operand order. Together with an
  inode copy written `.ipage = .ipage` and the bank's first page kept in a local of its own, this took the
  frame from 0x2A8 to the target's 0x2A0 (5285 -> 467). Passing
  `bank = next.inode_t.bank` as the call's argument instead of a statement of its own gave 455 -> 35. The order
  `old_last_page = ...; old_bank = bank; moved++;` gave 35 -> 0.

Failed experiments that would otherwise be repeated:

- A pad local in the 521-instruction builder grew its frame to 0x88. Remove the `register` local instead.
- ido-7.1 was worse than ido-5.3 on the Controller Pak routine (1385 against 0).

What is controlled evidence and what is one function:

The chain commute was seen in three functions and the cursor steps in one parser, at two call sites per
loop. The rest each come from one function.
