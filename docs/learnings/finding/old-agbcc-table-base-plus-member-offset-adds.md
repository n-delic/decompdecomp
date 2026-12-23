---
title: agbcc: adds rB,#K after a pool literal means the table starts at the literal and K is a member offset
kind: finding
compiler: old_agbcc -mthumb-interwork -O2
evidence: verified
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags: a 48-instruction GBA function, `old_agbcc
-mthumb-interwork -O2`. The target loads a table address from the pool, scales the index by 12, does `adds rB, #8` on
the loaded address, then adds the index and loads.

The source change, and the measured result before and after (scores, the judge used): the draft had named the field's
address as the table (`extern s32 D_083C46C0[][3]; D_083C46C0[i][0]`, 360 in the app). Naming the table at the pool
literal and taking the offset, `extern s32 D_083C46B8[][3]; D_083C46B8[i][2]` (or a record with a member at 8), scored
0 with no other edit. The app's judge says the wrong spelling is "a pointer to D_083C46C0 where the original has
0x083C46B8".

Failed experiments that would otherwise be repeated: the literal-address form `*(s32 *)(0x083C46C0 + i * 0xC)` scored
435; `prove_chain --families all` on the draft found no child better than 360.

What is controlled evidence and what is one function: one function, both spellings scored by the app's own judge.
