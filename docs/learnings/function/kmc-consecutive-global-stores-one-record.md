---
title: Five neighbouring word globals stored in one block are one record, stored in member order (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

An N64 racing game's 139-instruction actor-timer update, KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2` (the
project's own profile). Its first block initialises five neighbouring words (`D_8008A948` .. `D_8008A958`) and
reads one field through the actor: the target stores the first word, then reads `arg0->8->0x18`, then stores
`0x1000`, `0`, `0` and last the field value, each store with its own `lui $at`, and the actor's byte store in the
following call's delay slot. The saved best (390) had five separate `extern s32` globals and the field read
hoisted above the guard into a search scaffold (`__repair_hoisted`, field_load_hoist's output).

The source change, and the measured result before and after (scores, the judge used):

1. The five words as one record, `typedef struct { s32 *p; s32 a; s32 b; s32 c; s32 d; } Blk; extern Blk
   func_8008A948;` (the project's name for the first word), the block's stores written as its members in member order (`.p`, `.a` = the field read, `.b`, `.c`,
   `.d`).
2. The hoisted scaffold put back at its use inside the guard.

Isolated judge (`fast_judge.py`, the app's judge): saved best 390; edit 2 alone 420; edit 1 with the hoist kept 215;
edit 1 in the saved best's statement order 1080; both 0. The app recorded the match (139 instructions, linked bytes
identical). Other reads of the words later in the function stayed scalar names; it makes no difference to the bytes.

Why (hypothesis, from GCC 2.7.2's alias rule, not read in a dump): a varying-address read inside a structure
(m2c's `M2C_FIELD` is a struct member) never conflicts with a fixed-address scalar store, so with separate scalar
globals the scheduler floats the field read above the first store. Members of a global record are fixed-address
structure stores, which do conflict with it, so the read stays after the first store and the remaining stores
keep member order.

Failed experiments that would otherwise be repeated:

- Separate scalar globals, every faithful order of the seven statements (field read in a local, 5040 orders less
  those reading it before it is set): best 340 with `M2C_FIELD` reads, best 220 with plain `*(T *)((u8 *)arg0 + k)`
  reads (the byte store then also follows source order). No order of separate scalars reaches 0.
- `grid.py` over the same statements ranks unfaithful orders first (the local read before it is set scores 200):
  check its top orders for read-before-set.
- `signatures.py` called the call's fifth argument an m2c guess because the callee's matched C takes four; the
  target stores it at `0x10($sp)`, and dropping it cost 1006. Check the stack argument slots before dropping one.

What is controlled evidence and what is one function:

One function. The scaffold edit and the record edit were each measured alone and together; the alias explanation
is a hypothesis consistent with those measurements. The library had no family for either edit (decomprepair
0.6.1127: `neighbour_globals_record` needs one global reached off another's base register, which separate `lui $at`
stores never show); repair list request 1797910283-6950 asks for the combined child.
