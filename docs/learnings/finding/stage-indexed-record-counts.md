---
title: Read the counts before publishing an indexed packet
kind: finding
compiler: sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
families: stage_indexed_record_counts
date: 2026-12-12
---

One N64 renderer wrote a packet address into an indexed record, then
incremented a separate global draw counter and decremented the remaining
count in that record. The target read both counts before storing the
packet address. The stores kept their original order.

Staging both reads in the packet block across six adjacent command pairs
moved the linked score from 202,618 to 194,013. Replacing the indexed
access with a shared record pointer scored 202,813. Separately loading
the vertex payload pointer before the pair took the staged candidate to
193,653.
