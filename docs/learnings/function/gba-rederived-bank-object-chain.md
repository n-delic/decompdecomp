---
title: A global bank-and-object chain re-derived at each use is one accessor on typed records (old_agbcc)
kind: function
compiler: old_agbcc -mthumb-interwork -O2
evidence: observation
date: 2026-12-23
---

A 90-instruction GBA function: a minimum search over a list, then three member stores on the winner. Every access
starts again at a global pointer: `g->banks[g->cur]`, then `bank->objs[bank->hdr->base + i]`. The saved best (2325)
was a search child of the m2c draft with one `M2C_FIELD` chain and one record type per use.

The change, judged by `fast_judge`: records typed from the load offsets, one accessor for the bank and one for the
object, a `for` loop with the call to the bank accessor in its condition, `<=` on the signed key, and an `s32`
parameter although only its byte is stored (a `u8` parameter adds `lsls; lsrs` at entry: 400). Exact. Inline
functions, macros and reading the key once into a local are all exact too; `objs[i + base]` instead of
`objs[base + i]` scores 15.

The saved best also held `*(s32 *)*(u8 *)(p)`, a pointer load narrowed to one byte, which is not a working
program. Reading a word there gives 2065 (decomp-repair `thumb_pointer_loaded_as_byte`), from where the library's
families reach 1070; from the saved best they stall at 2325. Check a saved best for this shape before tuning it.

One function; the rest is a repair request for the typed rewrite.
