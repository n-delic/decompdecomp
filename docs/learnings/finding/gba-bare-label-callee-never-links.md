---
title: gba draft calls a bare luvdis label that no symbol table resolves
kind: finding
compiler: old_agbcc -mthumb-interwork -O2
evidence: verified
date: 2026-12-04
---

A near miss whose one differing row is a call target ("1 operand", `bl #...` against `bl #...`, saved at 10): the C
calls `_0801XXXX`. luvdis writes `bl _ADDR` where it found a call target but made no function there (here the callee
was left as `.byte` data, a function the split missed), m2c drafts that name, and the Thumb linker answers
"`_ADDR` is not a known function". The rows alone do not say so; the judge's detail line does.

The fix is the name: `sub_ADDR` spells its address and links. A 103-instruction function (old_agbcc,
`-mthumb-interwork -O2`) went 10 -> 0 with that rename and nothing else; the app's judge accepted it.
`prove_chain.py --families all` found no child below 10 (384 scored) and the saved best had been through the Deep
Permuter: the families that rename callees read `jal` only.

The app now gives drafts and briefs `bl sub_ADDR` for a label outside the function (`consoles/gba/split.py`,
`label_calls`), and decomp-repair `luvdis_label_symbol` renames the labels in C already saved. `fast_judge.py --diff`
prints the judge's reason before the rows.

Not fixed here: the missed function itself is a split gap (a callee two `bl`s name and no function covers).
