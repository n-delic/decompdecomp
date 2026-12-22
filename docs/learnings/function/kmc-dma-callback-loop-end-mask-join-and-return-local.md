---
title: An audio DMA-cache callback: the loop's end hoisted, the parameter stepped in place, the mask sunk after the join with the early return through the shared local (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 97-instruction N64 audio DMA callback, the libultra demo's `__amDmaCallBack` (n_audio sample): it walks the used
DMA-cache list for a buffer holding `[addr, addr + len)`, returns its physical address if found, else takes a buffer from
the free list, links it in, starts a PI DMA for `addr & ~1` and returns the physical address plus `addr & 1`. KMC GCC 2.7.2
`-G0 -mips3 -mgp32 -mfp32 -O2`, the project's own profile. Target signals: `addu $a0, $s3, $a1` in the prologue (the end
is computed once, before the loop), a `sltu` break test before an `slt` hit test (unsigned `start > addr`, signed
`end <= buffEnd`), `lastDmaPtr = dmaPtr` in the hit test's delay slot, and the free-list head read and written through one
address register (`lui; addiu $v1; lw 0($v1); ...; sw 0($v1)`).

The source change, and the measured result before and after (scores, the judge used):

Writing the demo's source with a typed record (`{ next, prev, u32 startAddr, u32 lastFrame, char *ptr }`) gave 615 from
the m2c draft's 1860; the only rows left were the free-list head's address, and reading it through a pointer local
(`DmaBuffer **ff = &gDmaCacheFree; dmaPtr = *ff; *ff = dmaPtr->node.next;`, or the global as a one-element array) was 0.
decomp-repair `symbol_address_local` finds that step by itself (615 -> 0 in one prove_chain step).

From the m2c draft the library reaches 675 (`prove_chain --families all --max-judged 0`) and stops. The edits from there,
each judged with the app's judge (fast_judge.py):

| edit | alone | together |
|---|---|---|
| A: `end = a + b;` before the loop, `while (p) { if (p->start > a) break; else if (end <= buffEnd) {hit} last = p; p = p->next; }` | 675 -> 420 | |
| B: `d = a & 1; a -= d;` (the parameter stepped in place, later reads of m2c's `s = a - d` as `a`) | 675 -> 610 | A+B 355 |
| C: `buffEnd = p->start + 0x800;` as the loop body's first statement | | A+B+C 145 |
| H: m2c's `t = (n * 0x18) + T; ..; n += 1; f(t, ..);` as `f((n++ * 0x18) + T, ..)` | 145 -> 85 | |
| E: the `d = a & 1; a -= d;` m2c copied to the end of both arms of the `if`/`else`, written once after the join | 85 -> 170 | |
| D: the hit arm's `return f(expr);` as `buf = expr; return f(buf);`, `buf` the local the last `return f(buf) + d;` passes | 85 -> 235 | E+D 0 |

The rules for H, E and D are decomp-repair #4295 (new sites of `call_argument_global_postinc` and
`mask_at_use_shared_call_local`, both first written for the same callback under SN GCC 2.7.2); A, B and C are on the repair
list (1797931964-4f6d).

Failed experiments that would otherwise be repeated:

- Sinking the duplicated mask/step after the `ptr` load instead of right after the join: the same 0 with H and D, 290 without.
- The hit arm's pointer in the shared local before E and H (on the 355 source): 500; with C: 295.
- Removing the stray second argument the library's `live_register_call_arguments` added to `alUnlink`, or `arg0` as `s32`:
  no change at 145.
- Without B the final source is 453, without C 215: all six edits are needed.

What is controlled evidence and what is one function:

One function. The table's scores are the app's judge on this function only; the reference source being exact is the
strongest evidence that the shape (typed record, end hoisted, parameter stepped in place) is the original one.
