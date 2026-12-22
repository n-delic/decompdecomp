---
title: A global record pointer read back after an array store is a record member, and a table base set before the if (KMC GCC 2.7.2)
kind: function
compiler: KMC GCC 2.7.2 (gcc-2.7.2-kmc) -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

An N64 racing game's two-player record setup, 127 instructions, KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2` (the
function's own profile; no change). For player one, and again under `if (playerCount == 2)` for player two:
`G = &TABLE[idx]; MARKS[idx] = -1; copyString(NAME, G->name); TABLE[idx] = *G;`. G is a global record pointer, TABLE is
an array of 0x5DC-byte records, and the copy is GCC's movstrsi loop (16 bytes a pass, then a 3-word tail).

Target rows the plain C missed:
- `lui $a1, %hi(G); addiu $a1, $a1, %lo(G); ... sw $v0, 0x0($a1); ... sh $v0, %lo(MARKS)($at); lw $a1, 0x0($a1)`:
  G's address is held in a register, and G is read back after the `sh`. Plain C folds the read into the stored value's
  register (`addiu $a1, $v0, 2` before the store).
- `lui $s0, %hi(TABLE); addiu $s0, $s0, %lo(TABLE)` right before the `bne` of `playerCount == 2`. Plain C builds it
  inside the `if`.

The source change, and the measured result before and after (scores, the judge used):

All scores are from `fast_judge.py` (the app's judge-worker); the app recorded the 0.
- saved best (m2c's goto word-copy loops, `void *` globals): 3190.
- typed C with `typedef struct { s16 id; u8 name[0x5D6]; s32 pad; } Rec;`, `TABLE[idx] = *G;`: 2090. A byte-only
  record gives the lwl/lwr arm and an alignment test: a word member is needed.
- G as a record member (`extern struct { Rec *p; } G;`, or the view `((struct { __typeof__(G) m; } *) &G)->m` on the
  store and the read, with the extern as declared): 420.
- the table base in a local set before the `if`, `tbl = TABLE; if (playerCount == 2) { G2.p = &tbl[i]; ... }`: 0. Either
  use inside the `if` through the local is enough.

Why (cse.c, `note_mem_written` and `invalidate_memory`): a store through a varying address that is a sum (an array
element, `TABLE[idx]` or `*(MARKS + idx)` alike) sets only `nonscalar`, which removes the memory entries marked
`in_struct` and keeps the scalar ones. A scalar global's stored value survives the `sh`, so its read is folded. A
member's entry is `in_struct`, so it is removed and read back, and both accesses share the address register. In the
game the pointer is a member of a 0x30-byte per-player record (the player's index byte is at +1, the pointer at +0x1C,
and player two's fields are 0x30 further on).

decomp-repair rules `global_pointer_store_reload_view` and `branch_symbol_base_local` (#4405) make these two steps.
From the draft with its record copy written, `prove_chain --families all` now reaches 0:
`global_pointer_store_reload_view` 1110, `branch_symbol_base_local` 690, `table_read_width` 290,
`callee_arity_trim` 0. The record copy itself (m2c's aligned 16-byte loop plus tail as one word-record assignment) is
repair request 1797950373-1df4 (`block_move_struct_assign`).

Failed experiments that would otherwise be repeated:

- `Rec **p = &G; *p = ...; (*p)->name`: 2090. CSE folds the constant pointer.
- The -1 store as pointer arithmetic instead of a subscript: no change (both are PLUS addresses).
- Only the store through the record view, with the read plain: 1490. The read has to be a member too.
- `Rec *tbl = TABLE;` at the top, used in both blocks: 645. The local has to be set right before the `if`.

What is controlled evidence and what is one function:

One function. The cse.c reading is from the compiler's source and fits every measured step, but it was not traced
in the dumps.
