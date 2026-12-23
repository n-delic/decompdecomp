---
title: A per-view loop as a for, and a list scan's cursor stepped in the header (KMC GCC 2.7.2 -g)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: verified
date: 2026-12-23
---

A 193-instruction N64 per-view object visibility update (func_80221204): a list walk inside a loop over a global
view count, scanning a list of visible cells, then a second walk with float height tests.

Exact with plain typed C under `-g` (the project default, without `-g`, is not exact). From the saved best
(1361 under `-g`), in this order: the flag word re-read from the object in place of local copies (946), an unsigned
inner counter for the `sltu` (546), the list subscript written as a cursor, `for (i = 0; i < n; i++, cells++)` with
`*cells` (461), and `v = 0; if (n != 0) { do { ..; v++; } while ((u32) v < (u32) n); }` over the global written as
`for (v = 0; (u32) v < (u32) n; v++)` (0). The last two are decomp-repair rules `counted_subscript_cursor_step` and
`guarded_nonzero_unsigned_do_while_for`.

Failed spellings for the list scan, judged on the typed rewrite (exact with the cursor): `cells[i]` with the count
and list in locals 225, without the list local 330. One function; not a controlled compiler test.
