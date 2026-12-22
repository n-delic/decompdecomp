---
title: two cursors and an end pointer set after a hoisted constant were two indexed counters
kind: finding
compiler: KMC GCC 2.7.2
evidence: observation
date: 2026-12-22
---

A 49-instruction N64 leaf-loop encoder (one call to a fill routine, then a loop over a text), KMC GCC 2.7.2
`-G0 -mips3 -mgp32 -mfp32 -O2 -g`. The target loads a comparison constant and only then sets its cursors and end
pointer (`li $t0,0x20; move $a0,$s1; addu $a2,$s0,$a0; move $a1,$s2`), and the source cursor steps only in the arm
that used a byte. That order means strength reduction made the cursors: the source was

    j = 0;
    for (i = 0; i < n; i++) { if (src[j] != 0) { ..src[j].. dst[i] = v; j++; } else { dst[i] = 0; } }

and not m2c's `if (n != 0) { d = dst; end = n + d; s = src; do { .. s++; .. d++; } while (d < end); }`.

Measured with the app's judge: the permuter's best (m2c's loop) scored 220 without `-g` and 60 with it, the only rows
left being that constant and the cursor setup the other way round. The rewrite alone scored 160 without `-g` and 0
with it. The inner `goto` search loop could stay as m2c wrote it. decomprepair rule `end_pointer_skip_cursor_for`.
