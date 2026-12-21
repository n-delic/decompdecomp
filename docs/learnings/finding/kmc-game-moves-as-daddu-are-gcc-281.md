---
title: A KMC game whose moves are daddu was built by GCC 2.8.1 and its GNU as
kind: finding
compiler: gcc-2.8.1-pm -G0 -mips3 -mgp32 -mfp32 -O2 (project default gcc-2.7.2-kmc)
evidence: verified
date: 2026-12-21
---

What the code looked like: two N64 sports games imported with KMC GCC 2.7.2 (`-G0 -mips3 -mgp32 -mfp32 -O2`) had
9,047 open functions whose register copies are `daddu rd, rs, $zero` (`...2D`) and never `addu`/`or`; none had ever
matched, while all 68,153 matched functions of KMC games copy with `addu`. One game's small open functions sat at
score 1: every row a `move` whose bytes differ (`0080882d` in the target, `00808821` compiled), nothing else.

The rule: the `move` macro is expanded by the assembler. KMC GCC 2.7.2's GNU as 2.6 writes `addu` under `-mgp32`;
`-mgp64` writes daddu but also 64-bit saves (`sd`), so the score rose from 1 to 1,202. gcc-2.8.1-pm (GCC 2.8.1 and its
own GNU as) with the function's unchanged flags writes daddu and keeps 32-bit saves.

Measured (app judge, `compiler_experiments` then `suggest` per function, saved C unchanged), on a copy of one game:
of its 2,615 open functions with saved C, 585 were exact under gcc-2.8.1-pm (550 applied; 35 held by a claim), 1,323
scored lower than before, 707 no better. By saved score: 320 of 339 at 1-20, 129 of 203 at 21-200, 136 of 2,071 above.
The SN assembler packs (gcc-2.8.1-pm-sn-as: 1; sn-n64-272-0001-as0004: 160) do not write it.

Failed experiments: the repair library alone (`prove_chain`, every family, 800 judged children) on the 373 small
near misses of that game: 10 matches, and most others stopped at the move rows. Dropping `-mgp32`: 1,202.

What is controlled: the profile change alone, the source unchanged, judged by the app; the probe rule
(`mips_profile_evidence.moves_with_daddu`, family `gcc281_assembler`) fired on 284 of 400 open functions sampled there.
