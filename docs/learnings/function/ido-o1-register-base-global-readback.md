---
title: IDO -O1 setter needs a register array base and the global read back instead of m2c's temporary
kind: function
compiler: ido-5.3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: observation
date: 2026-12-18
---

What the function (or case) looked like and the exact compiler and flags:

A 63-instruction N64 setter (`ido-5.3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul`) that stores a byte
argument, loads a record pointer out of a table inside a global array (`D + arg0 * 4 + 0xE12C`) and points about twenty
globals at offsets of that record and of the array. m2c wrote the record pointer into a `register u8 *temp`, stored it
to one global and then read `temp + k` for every other global; the array was spelled `D_80110A00 + k` each time. Only
register rows differed (29): the target keeps `&D_80110A00` in `$a1` and the record pointer in the temporary `$t8`
the whole way, never in a register local.

The source change, and the measured result before and after (scores, the judge used):

The app's judge (`fast_judge.py`, confirmed with `compile_and_diff`):

| edit | alone | combined |
| --- | --- | --- |
| saved best | 145 | |
| `register u8 *base; base = D_80110A00;`, every `D_80110A00 + k` as `base + k` | 180 | |
| drop `temp`: `D_8011F230 = <load>;` and every later `temp + k` as `D_8011F230 + k` | 450 | 5 with the base |
| the load's address as `((u8 **)(base + 0xE12C))[arg0]` | 175 with the base | 0 |

The register base is the original's register local (IDO gives the free `$a1` of a one-argument leaf to it). The
record pointer was never a local: the source stored the load straight into the global and read the global back; ugen
at -O1 still holds the stored register as that global's value across stores to *other named globals*, so it never
reloads (hypothesis from the scores, not read in IDO's source). Each edit alone is worse, so a greedy search cannot
take either: decomp-repair `ido_register_base_global_forward` offers both as one child (and each alone). The last
step (index after the constant offset) came from the library's existing `embedded_assign_first_use`.

Failed experiments that would otherwise be repeated:

- Two register locals (`register u8 *base, *temp`): 180/190 (the second lands in `$a2`, not `$t8`).
- `temp` or `base` as a plain local: 315/600 (frame homes).
- `prove_chain.py --families all` from the saved best: nothing in 400 children; `symbol_address_local` emits the
  base as a plain (non-`register`) local, and the older `global_store_forward` skips pointer globals (`extern u8 *G;`
  never matches its declaration pattern).

What is controlled evidence and what is one function:

One function. The ugen read-back rule (a global's stored register reused after stores to other globals) explains the
score but was not tested in isolation; write the global read-back first when m2c's temporary is stored to a global
and then only read.
