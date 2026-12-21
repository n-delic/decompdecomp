---
title: A ring buffer index loaded twice in a row is a volatile read again after the slot's member store (SN GCC 2.7.2)
kind: function
compiler: sn-n64-272-0006 -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: verified
date: 2026-12-21
---

A 23-instruction N64 helper that takes the next slot of a 32-entry request ring, writes its type and sends the slot's
address to a message queue. The target loads the index twice through one base, `lui $a2; lw $v0, %lo(G)($a2);
lw $v1, %lo(G)($a2)`, builds the slot's address, then `addiu $v1; andi $v1`, stores the slot's first word
(`sw $a0, 0($a1)`) and stores the index last. The draft was for KMC GCC 2.7.2 (saved best 250).

The source is three changes that only work together, with G the index:

```c
slot = &ring[G];
slot->type = type;       /* a record member, not *(s32 *)p = type */
G = (G + 1) & 0x1F;      /* G is declared volatile; no temporary */
```

Scores (the app's standalone judge, this profile), from m2c's `t = G; t += 1; p = G * 0x24 + BASE; G = t & 0x1F; *p = v;`:

| order (store, then `G = (G + 1) & M`) | volatile | member store | score |
|---|---|---|---|
| no | no | no | 625 |
| no | yes | no | 625 |
| no | no | yes | 625 |
| yes | no | no | 820 |
| yes | yes | no | 860 |
| yes | no | yes | 380 |
| yes | yes | yes | 0 |

`sn-n64-272-0004` at `-O2` gives 0 as well; at `-O1` both builds give 550, and KMC GCC 2.7.2 `-O2` gives 1720. Making
only the second read volatile, `(*(volatile s32 *)&G + 1)`, is also exact.

The likely reason, from the results and not from a dump: `volatile` keeps cse from reusing the first load, and the
member store at a varying address is known not to alias a plain scalar at a fixed one, so the scheduler may lift the
second load above it. Through a plain `s32 *` the store may alias the index and the load stays below it.

What failed: stepping a temporary before or after the address with a volatile index (60-70: the registers of the two
loads swap or the step sits early); the library's families alone (`prove_chain --families all`: 625 -> 180, then stuck);
earlier attempts at `-O1 -fschedule-insns2`, which stopped at 70.

decomp-repair rule `ring_index_reread_after_member_store` writes the three changes as one child: 625 -> 0 from the draft.
