---
title: SN 2.8.1 closer attempt under another profile, two saved registers swapped, one fenced assignment
kind: function
compiler: sn-n64-281 -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64
evidence: observation
date: 2026-12-14
---

What the function (or case) looked like and the exact compiler and flags:

A 49-instruction N64 C++ method (vtable slot 3) in a game that mixes KMC GCC 2.7.2 and SN GCC 2.8.1: it steps a signed
16-bit field toward a target by a speed derived from a timestamp delta (`(now - last) >> 2`, at least 1, negated by a
flag), clamped with two `abs` calls. Its range profile was KMC (`-G0 -mips3 -mgp32 -mfp32 -O2`, best 465 after 36
attempts); an agent's try_compiler had kept a 50 under SN 2.8.1 `-mfp64`, which nothing worked on further. The target's
`addu` moves, `lui $v0; lw` of the global and `beql` fills say SN.

The source change, and the measured result before and after (scores, the judge used):

The kept SN attempt's only rows were `$s1`/`$s2` exchanged between the speed (7 refs over 16 insns, priority 0.88) and
the field difference (4 refs over 11, 0.73): global.c gave the speed the first saved register. Wrapping the
difference's assignment in `do { diff = a->f24 - a->f1C; } while (0);` raises its references' loop-depth weight past
the speed's, and it takes `$s1` (50 -> 0, fast_judge with `--toolchain sn-n64-281`, then a compiler_experiments trial
and `suggest`: matched with the SN profile for this function only). decomp-repair already offered that child
(`loop_depth_tie_repairs`, variant `parameter_read_scope`, the second of its two children from the kept attempt). The
gap was the app: profile_drafts repaired drafts only at a neighbours' -O level, never the closest attempt under another
compiler; it now repairs that one too when it beats the function's own best.

Failed experiments that would otherwise be repeated:

Declaration order, `if`/`else` versus the ternary, either polarity, dropping the `s0` call-result local, `s16` versus
`u16` for the field update and routing the delta through the speed local all compiled to identical instructions (50).
A fence around the clamp statement, or around both, was 55.

What is controlled evidence and what is one function:

One function. The priority arithmetic is from explain_regs.py on the compile (refs, live length, global.c order).
