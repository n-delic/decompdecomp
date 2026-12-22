---
title: IDO -O2, the SDK's raw cartridge DMA (EPI_SYNC) from a draft that reads the handles through a record type
kind: function
compiler: ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-22
---

What the function looked like: a 120-instruction N64 SDK function set to `ido-5.3 -O1 -mips2`, saved best 11699 (5290 under
`-O2 -mips2`). It starts like the raw EPI write and read (docs/learnings/function/ido-o2-epi-sync-domain-guard-from-m2c-draft.md),
then stores a physical address, a cartridge address and, in a two-case `switch` whose `default` returns -1, a length.

The match: the matched write's macro and record, unchanged, with the DMA's own tail after it, every register store a volatile
store to the literal address. It scored 0 on the first compile. The raw read is the same macro too, so once one of these
functions is matched, write its siblings from its C instead of tuning their drafts.

From the saved best, whose reads were `((Rec *) h)->x` and whose poll went through a `register u32 lit = 0xA4600010;` (scores
under `-O2 -mips2`; the edits are applied to the 5515 source):

| edit | score |
|---|---|
| saved best | 5290 |
| the timing and address stores as volatile literal stores (all that `ido_epi_sync_domain_guard` finds here) | 5515 |
| and only the poll as one loop on a kept volatile read | 4050 |
| and only the domain byte in a local, the table looked up again inside the guard | 4355 |
| and only the three remaining register stores (`osVirtualToPhysical`'s result, the two lengths) as volatile | 6180 |
| all of them | 40 |
| and the current handle's field first in each test, `if (p->x != h->x)` | 0 |

- With record members the `beq` operands follow the written order, so the current handle's field comes first, as in the macro.
  With `*(u8 *)` casts throughout, the handle's own field first is right (the earlier entry).
- From the version at 40: without the poll 5020, without the second lookup 3670, without the three stores 615.
- No effect: a `p = arg0` copy in each arm, an extra `(u8)` cast on one field, the type byte `volatile`.

decomp-repair `ido_epi_sync_domain_guard_member` does all of it in one child (5290 -> 0).

A trap when running a rule by hand: `get_assembly` answers one page, and a rule whose guards read the listing then skips the
sites whose instructions are on another page. The raw read scored 3145 that way and 2125, then 0, with the project's whole
`asm/nonmatchings/**/FUNC.s` as `--asm`.
