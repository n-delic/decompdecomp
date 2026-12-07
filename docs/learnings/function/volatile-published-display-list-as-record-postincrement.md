---
title: volatile published display list as record postincrement
kind: function
compiler: SN GCC 2.8.1 (sn-n64-281) -G0 -mips3 -O2 -mfp64
evidence: verified
date: 2026-12-02
---

What the function (or case) looked like and the exact compiler and flags:

An N64 HUD routine (615 instructions), SN GCC 2.8.1 `-G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64`. Its saved best wrote five display-list commands through `s32 *` word pointers at hand-placed offsets and kept every cursor store with `*(void * volatile *)&gDisplayListPtr = p;`; 8 rows (cursor stores and word stores in another order) remained.

The source change, and the measured result before and after (scores, the judge used):

`typedef struct { u32 w0; u32 w1; } Rec; extern Rec *gDisplayListPtr;` and per command `c = gDisplayListPtr++; c->w0 = ..; c->w1 = ..;`: 160 -> 0 (app judge). The cast form `c = (Rec *)G; G = c + 1;` scores 110 (the target loads the cursor into one register and copies it, the postfix shape). Hypothesis: GCC 2.x has no dead-store pass, so every cursor store survives without volatile, and record-member stores (MEM_IN_STRUCT_P) do not invalidate the scalar global in cse, so it is not reloaded. decomp-repair family `volatile_publish_cursor_record` (0.6.650) emits the child from the saved best.

Failed experiments that would otherwise be repeated:

The existing cursor families (display_cursor_record*, cursor_record_postfix, gbi_post_increment, gbi_macro_*) produced no child from the volatile-publish spelling. Earlier agents: macro spelling with int word stores 5440 (reloads), direct store reorders 180.

What is controlled evidence and what is one function:

One function; the aliasing explanation is not checked against alias.c line by line.
