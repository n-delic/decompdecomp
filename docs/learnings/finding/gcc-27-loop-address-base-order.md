---
title: GCC 2.7.2 can base combined loop addresses on the last eligible field read
kind: finding
compiler: SN GCC 2.7.2 (sn-n64-272-0001) -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-12
---

A large Nintendo 64 renderer processes 16-byte face records. Its two visible quad loops advance both a pointer to the record and a second pointer used for indexed halfword reads. The linked target initializes the second pointer at byte offset 10. The draft initialized it at byte offset 2.

In the 2.7.2 loop pass, `record_giv` prepends each general induction variable to its class. On this MIPS build, `combine_givs` walks that list in reverse discovery order and tries replaceable expressions first. When the face reads can all share a single reduced pointer, the last eligible address encountered by the pass can become the base. The scheduler can later issue the reads in a different order.

Move the actual texture halfword read and its two coordinate calculations just after the last packed index read. The crossed statements only read the face and color records or update independent local scalars. Before the move, the `.loop` dump shows the packed index at offset 2 as the base. After the move, it shows the texture word at offset 10 for both visible quad loops. The linked judge score improved from 107,346 to 104,176. The 400-byte frame and 11,788 candidate instructions were unchanged.

Moving only the coordinate scales left the original address read in place. Keeping a separate explicit cursor for the biased address also regressed in earlier trials. Inspect the `.loop` dump when the target and candidate use different bases for equivalent field addresses.

The before and after dumps use the same source apart from the read and its two consumers, the same original compiler and flags, and the same linked target. The score remains nonzero. The `stage_native_texture_anchor` repair offers the observed quad rewrite.
