---
title: A state machine's twin differs only in struct offsets and needs -g
kind: finding
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: observation
date: 2026-12-23
---

A 224-instruction N64 per-object state machine (a `switch` on a state byte with a float blend), saved at 2295 after
50 reuse and repair trials. A matched function with 100% similar instructions had the same code on a struct whose
fields sit 0x74 higher, with another callee at the end.

Taking that function's C and changing every field offset (all six, at every occurrence) and the callee's name scored
740 under the project's flags and 0 with `-g` added (the app's judge). The rows left without `-g` were empty delay
slots (`nop` after a float constant load and before `jr ra`), which is the tell for `-g`.

The app's twin draft substitutes only literals that occur once (`similar_matches.literal_variants`), so it could not
write this candidate; that mapping is on the repair list. One function: a lead, not a controlled result.
