---
title: KMC 2.7.2 graphics-task submitter, a scalar display-list cursor, record-member reads and a volatile task counter (3030 -> 0)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 152-instruction N64 function that closes the frame's display list and submits it as an RSP task, KMC GCC 2.7.2
`-G0 -mips3 -mgp32 -mfp32 -O2` (its own profile, unchanged). It saves the cursor, calls two helpers, writes three
packets (`0xDE000000`/result, `0xE9000000`/0, `0xDF000000`/0) through a cursor global that is a member of a 12-byte
bss record (`%hi(sym + 0x4)` in the listing), fills an OSTask-shaped record at `+0x28` of its parameter (data size
`(cursor - glist) * sizeof(Gfx)`, `sra 3; sll 3`), copies five consecutive scalar globals into consecutive fields,
stores `osGetTime()` minus a `u64` global (the high word loaded dead into `$a2`), then stops and restarts the scheduler
thread around a counter increment and sends two messages. The saved best (3030) was m2c-shaped: an explicit local for
the cursor and `M2C_FIELD` stores.

The source change, and the measured result before and after (scores, the judge used):

Isolated judge (`fast_judge.py`, equal to the app's), from a rewrite with the SDK packet shape
`{ Gfx *_g = cursor++; _g->w0 = ..; _g->w1 = ..; }`:

| step | score |
| --- | --- |
| cursor as a record member `G.glistp` | 9760: reloaded after every packet store |
| as `*(Gfx **)(G + 4)` (also `&G[4]`, a `(u32)` sum) | 7585: no reload, but `&cursor` kept in `$s0` across the calls |
| as the address-named scalar `extern Gfx *D_<G+4>;` | 4485 |
| `T *t = arg0;` split, `t = arg0;` just before the first call | 4455 |
| the five scalar globals read as members of one record global (`extern Info5 D_X; t->f[0] = D_X.a; ...`) | 320 |
| the yield pointer as its own symbol at the RDP buffer's end (`extern u64 D_<addr>[];`) | 120 |
| the counter `extern volatile u16`, `G += 1;` | 0 (app: matched, linked bytes identical) |

Why, as far as the dumps show (cc1 `-da` through `passes.py`):
- cse keeps a fixed-address memory value across a store through a varying address only when the store is in-struct
  and the remembered load is not: a member or array-element cursor is reloaded after each packet store.
- `memory_address` forces a constant address `sym + 4` into a pseudo at expand, and cse shares that pseudo for every
  use (a saved register across the calls); a plain `symbol_ref` (a scalar global) is folded back into each `lw`/`sw`.
- cse turned the adjacent `arg0 = $a0; t = arg0;` round because `t` lives longer, so the prologue's `move` went to the
  wrong saved register; the target copies it in the first `jal`'s delay slot.
- Scalar global loads float to the block's top past the in-struct stores to the record; as members of a global
  record they are in-struct and stay behind them, each with its own `lui`.
- The target materialises the same address twice (`lui/addiu` for `output_buff_size` and again for `yield_data_ptr`):
  two symbols at one address, which cse cannot share.
- Our schedule already had the target's order (`lhu; move $a0; addiu; sh; jal`); reorg then pulled `move $a0,$s1`
  back into the slot. Past a volatile store it does not, so gas fills the slot with the store's `sh`. On a volatile,
  `G++;` as a statement loads the value twice (260); `G += 1;` loads once.

Failed experiments that would otherwise be repeated:
- The five globals as one record copied whole (`t->info = D_X;`): 4815 (one base register for all loads).
- 32 spellings of the thread pointer and the increment (`++`, `+= 1`, `= G + 1`, a pointer local) without `volatile`:
  all 120, identical instructions.
- `D_<G>` (the record's own address) for the cursor links to the wrong word: check the symbol's address first
  (`resolve_addresses`).

What is controlled evidence and what is one function:

One function, every step measured with the isolated judge and the final source confirmed by the app. The reload and
shared-pseudo explanations come from the cse and rtl dumps of these sources; the reorg explanation is read from the
sched2 order matching the target's. Library: decomp-repair rules `call_slot_extern_volatile_store` (extended with the
`+= 1` site, #4385) and `parameter_copy_initializer_before_call` (#4387); the record reads and the address-named cursor
are repair-list requests 1797948362-2f6e and 1797948362-0755, the second symbol at one address is request
1797887027-15ae.
