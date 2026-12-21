---
title: IDO -O1, a record defined in the unit shares one lui $at per 8-byte slot, so its third float gets its own
kind: function
compiler: ido-7.1 -g3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: verified
date: 2026-12-21
families: [overwritten_global_record_pair]
---

What the function (or case) looked like and the exact compiler and flags:

A 37-instruction probe in an N64 racing game, at the profile above (the function's own profile was wrong; this one is now
set for it alone). It copies three floats of its argument to three adjacent globals. The target builds the address of
the first and the third, not of the second:

```
lui  $at, %hi(G)      lwc1; nop; swc1 %lo(G)($at)
                      lwc1; nop; swc1 %lo(G+4)($at)     <- no lui, a nop in the load's delay slot
lui  $at, %hi(G+8)               swc1 %lo(G+8)($at)
```

m2c wrote the second store to the first global again (`G = p->y;`).

The source change, and the measured result before and after (scores, the judge used):

`typedef struct { f32 x; f32 y; f32 z; } Pos; Pos G;` (defined, not `extern`) with `G.x`, `G.y`, `G.z`: 150 -> 0 in
`fast_judge.py`, then an exact `compiler_experiments` trial in the app, applied to this function.

The rule (controlled, `compile_snippet.py ido-7.1`, five floats stored to one record at `-g3 -O1 -mips1`):

- defined in the unit, tentative or `static`: a `lui` at offsets 0, 8 and 16; the stores at 4 and 12 reuse it;
- `extern`: a `lui` for each of the five;
- the order matters: stores at 0x14, 0x18, 8, 0xC, 0x10 share only 8 with 0xC.

So a run of stores whose `lui` comes back at every multiple of 8 is still one defined record, not several objects.
That the assembler goes by the symbol's 8-byte alignment is a hypothesis: IDO's source is not public.

Failed experiments that would otherwise be repeated:

- only the address corrected, the globals left as separate `extern f32`: 200 (one extra `lui`), worse than the wrong draft;
- an `extern` record with member stores: 200;
- `extern f32 G[];` with `G[0]`, `G[1]`: worse still, the address goes to a temporary and the parameter is reloaded;
- `prove_chain.py --families all`: none of 293 children of the draft, nor of 297 of the corrected C, improved.
  `overwritten_global_record_pair` is the right repair and made no child: the second global has a project name here, not
  an address. That it needs the address in the name is read from its description; it is on the repair list.

What is controlled evidence and what is one function:

The `lui` rule is the snippet above. The match is one function; leaving the third float a separate `extern` also gave 0,
so the bytes prove a record of the first two only.
