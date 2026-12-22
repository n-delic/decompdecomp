---
title: m2c's do-while whose arms each step the counter is a for with continues, and one reused local is three webs (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function looked like: a 131-instruction N64 sound-voice refresh. It has two outer voices. For each one with a
sound and an enabled flag, an inner loop of two entries looks up a table sound (`-1` skips it), stops matching slots
over 16 sound slots until one reports stopped (a found flag), and, when found, sets volume, pitch and FX mix. The m2c
best wrote the inner loop as
`do { ..; if (t == -1) { j += 1; } else { ..; if (found == 0) { j += 1; } else { ..; j += 1; .. } } } while (j < 2);`.
It also reused one local, `var_s3`, for the outer test read (`var_s3 = *p; if (var_s3 != 0)`), the inner table index
(`var_s3 = *sp24`) and the found flag.

The target lays the skipping arms out as `beql $s4, $v0, test; addiu $s3, $s3, 1` and
`beql $s2, $zero, test; addiu $s3, $s3, 1`, falls into the found arm, and has the third step in the delay slot of
`jal alSndpSetPitch`. m2c's arms give `bnez $s2, else` with a step and `j` over it.

The source change, and the measured result (fast_judge, then the app's compile_and_diff: matched):
1. The loop as `for (; j < 2; j++)` with `continue` for the `-1` arm and the not-found arm, and the found arm's step
   dropped (no statement after it reads `j`). 345 -> 25. The do-while kept with `continue`s is 720, and moving the
   found arm into the `then` (`if (found) { .. } else { j++; }`) lets cross-jumping merge the two step arms: 945.
   Hypothesis, not checked in reorg.c: reorg steals the step at the `for`'s continue label into both branches'
   `beql` slots, and once both are redirected past it, the step fills the call's slot above it.
2. The inner read `var_s3 = *sp24` given its own local. 25 -> 10.
3. The outer test read given its own local (or inlined into the `if`). 10 -> 0. Steps 2 and 3 alone on the saved best:
   385 (outer only), 370 (both).

Failed experiments that would otherwise be repeated: a clean index-form rewrite (typed slot record, `gSfxVoiceIds[]`
index, `D_80134384[i][3]`) lost the target's two spilled loop copies (`sw $s7, 0x24($sp)`, `sw $fp, 0x2c($sp)`)
and the frame went to 0x50: 3442. The saved best's `sp24`/`sp2C` copies are what give the target's frame. Use them.
`prove_chain --families all` (pinned v0.6.716, 400 judged) and the current library's 268 children stayed at 345.

What is controlled evidence and what is one function: one function. Step 1 is the decomp-repair rule
`arm_step_do_while_for_continue` (RetroReversing/decomp-repair#4140). Its child from the saved best judges 25, and it
gives no child on the matched C or when a statement after the step reads the counter. Steps 2 and 3 are one web split
that `local_web_split` gets half of: it joins the outer read's web with the found flag's (10). That is on the repair
list (1797909596-cfa2): a third web's assignment kills the value at the loop top, but any mention there keeps the
webs joined.
