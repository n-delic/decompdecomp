---
title: integer cursor to counter index
kind: function
compiler: KMC GCC 2.7.2 -G0 -mips3 -O2 -g
evidence: verified
date: 2026-12-06
---

A 53-instruction N64 resource-table fixer: an optional queued load, then a loop over a table whose entries are offsets
from the table's own address (`*(s32 *)(base + i * 4 + 4) += base`, a call per entry, bound re-read from the header
every pass), then a flag clear and a store of the table. Built with `gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g`;
the leading `jr ra; nop` (no filled delay slot) and the unfilled nops are the `-g` signs, and the function's profile
had been the default without `-g`.

The m2c draft walked the table with an integer cursor (`cur = base; ... *(s32 *)(cur + 4) ...; i += 1; cur += 4;`).
That scored 145 under `-g` with only register order and one copy move left. Written as the counter's index with no
cursor (`*(s32 *)(arg0 + i * 4 + 4)`), plus two plain copies of the table address (`hdr` for the loop bound, `base`
for the call and the add) and an address-taken unused local that sizes the frame, it was exact (0): the loop pass
makes the table pointer itself, so the target's registers (pointer, counter, base, argument, request, bound) fall in
the order its priorities give. Every spelling that kept the user cursor (a pointer or integer local, `do`-`while (0)`
weights on the base copy, the store through `hdr`) left base, argument and counter in the wrong order: the cursor is one
more pseudo with a priority of its own (0.83 against the counter's 0.5).

Scaffolding the match relies on: the `(void)&tmp;` frame padding (8 bytes), and `hdr`/`base` copies of the argument
(the target has three copies of it in `$s5`, `$s2`, `$s0`).

The rewrite is decomp-repair `integer_cursor_counter_index`: one controlled case; the source of the exact result is a
hand-written equivalent, not the permuter's.
