---
title: record-member stores let loop.c hoist a global loop bound (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc
evidence: observation
date: 2026-12-22
---

A 30-instruction N64 loop over a 0xA0-stride record array that writes three floats through a pointer each pass.
`gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2`. The target has `move $t0,$v0` before the loop (the bound kept in a
register) and a second pointer at `+4`.

With the stores written `*(f32 *) ((char *) out + 0x94) = x;`, the bound has to be a local copy (`key = n;`), and a
hand-written cursor `q = p + 4` stepped beside `p` (20 on the app's judge: two order rows). With the stores (and loads)
written as record members, `out->bottom = x;`, the source can name the global in the condition, `i < cellCount`, and
loop.c hoists the read itself; `q` is then dropped for `p + 4` / `p + 0x9C` (loop.c makes that pointer), and the
body reads the `+0x9C` pointer before the `+4` one: 0.

Failed: each change alone (cursor fold 510, global bound 770, member stores 20, read order 20); any three of the four
(60 to 755). The read order decides which offset loop.c's reduced pointer starts at (0x9C gives 450).

Every step has a library family (same_line_store_reverse, expanded_field_record_view,
m2c_value_temporaries_readback, lockstep_pointer_fold); only their composition is missing (repair request
1797956749-5b97). One function.
