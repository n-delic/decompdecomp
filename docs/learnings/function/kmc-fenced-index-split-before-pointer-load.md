---
title: base and index locals between two empty fences put a parameter's pointer load after the float load
kind: function
compiler: KMC GCC 2.7.2 -O2 -g
evidence: verified
date: 2026-12-23
---

A 134-instruction vertex transform (flags `-G0 -mips3 -mgp32 -mfp32 -O2 -g`): the target loads the element index,
the array base, `lwc1` of a float member, then `*out`, then `sll`/`addu`. The plain typed source (`o = *out;`,
`src = &model->verts[part->first];`, `x = (s32) part->x;`) scored 220 with `lw $a2` first, in every statement order.

Matched (0, app judge) with: `do { } while (0);`, `first = part->first;`, `verts = model->verts;`,
`do { } while (0);`, `x = (s32) part->x;`, `o = *out;`, `src = verts + first;`. The two fences are scaffolding.
decomp-repair rule `indexed_address_split_fenced` writes this form.

Failed: all 20 statement orders, f32 temporaries, a reused parameter, `const`/`volatile` types, `if (1) { }`;
one fence after `src` reached 60 only. In the same function a struct store through the global cursor hoisted the
global's reload out of the inner loop; word stores through `s32 *` kept it, and `b` read before `a` gave the order.
