---
title: KMC 2.7.2 adds a record field's offset last; a flat byte subscript folds it into the symbol
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 154-instruction N64 menu builder (KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2`) that walks a page's string table,
copies a save slot's name into a buffer with `sprintf` and passes the list to a drawing routine. Its saved best sat at
3101 for days (m2c byte sums, scratch frame arrays). The matched function just before it in the file is a 93% look-alike
(`neighbours.py`, `similar.py`): same loop, same buffer and list, one different call.

The target builds the name's address as `i * 0x2300 + %lo(A + 0x5A0) + E * 0x5DC`, then `addiu $a1, $a1, 0x2` in the
call's delay slot: the field offset is added last, apart from the record's offset in the symbol.

The source change, and the measured result before and after (scores, the judge used):

- The neighbour's C, renamed, with its one call replaced by this function's `sprintfFormat(buf, ...)` and the argument as a
  flat byte subscript `&saveSlotBuffers[menuCursorIndex][0x5A0 + D_800E21C0[D_800E218E] * 0x5DC + 2]`: 3101 -> 545
  (standalone judge `fast_judge.py`). The flat subscript folds `+ 2` into the symbol (`%lo(saveSlotBuffers + 0x5A2)`) and
  the sum's registers rotate around it.
- The same address as a record member, `saveSlotBuffers[i].recs[j].name` (a record with `recs` at 0x5A0, stride 0x5DC,
  `name` at +2), or an anonymous view `&((struct { u8 pad[0x5A0]; struct { u8 b[0x5DC]; } e[1]; } *) A[i])->e[j].b[2]`:
  545 -> 0, confirmed by the app (`compile_and_diff`, matched). On the old byte-sum best the same rewrite made the
  argument's region exact (3101 -> 2221, the rest of that best being wrong elsewhere).
- decomp-repair rule `byte_subscript_field_member_last` (#4393) offers it from both spellings, guarded on the target's
  `%lo(A + K)` and a trailing `addiu` of a constant.

Failed experiments that would otherwise be repeated:

- `prove_chain.py --families all --max-judged 0` from the 545 source: 245 children, none improving (before the rule).
- Earlier agents tuned the m2c byte-sum best (frame arrays, pointer cursors) for days; the neighbour's structure was the
  missing step, not a spelling of that best (queued as an app request: transplant a >= 90% similar matched neighbour).

What is controlled evidence and what is one function:

One function. The folding of a flat subscript's constants into the symbol, and the member keeping the field offset
separate, are observed here only; not traced in the compiler's source.
