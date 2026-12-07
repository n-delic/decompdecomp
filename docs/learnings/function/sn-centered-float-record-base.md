---
title: SN GCC reuses a centered record base across three float stores
kind: function
compiler: sn-n64-272-0001-as0004 -G0 -mips3 -O1 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-05
---

An N64 routine updates three float fields using other fields of the
same record. Its saved source scored 4500. An alternate assembler
trial scored 750 with an extra stack store and late float accesses
whose generated base offsets differed from the target. Correcting the
field declarations and dropping the extra store gave a 760 control.

The next trial reused a dead pointer local. A one-shot scope assigned
it a byte address calculated from the complete record and centered on
the first destination field. The three updates used the original
signed byte offsets from that address. The complete record declares
the accessed words as floats, so the typed accesses preserve their
field identities and the helper calls remain in order. The trial
scored 210 and resolved the late access differences.

A single explicit snapshot of the ordinary global mode word before
the existing nonzero and equality-to-one tests resolved the remaining
difference. No call or store intervenes between the two tests. The
app verified score 0 across 316 linked instructions and applied the
alternate profile for this function. Other direct spellings of the
mode tests scored 905. The preferred base and the snapshot spelling
were observed together with this record layout.
