---
title: KMC GCC cross-jumped display-list tails are per-arm packets written through a struct
kind: function
compiler: gcc-2.7.2-kmc
evidence: controlled
date: 2026-12-22
---

A 273-instruction N64 render-mode setter, `gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2`: a five-case `switch` on the
mode, each case writing an optional cycle-type packet, then a render-mode packet and a combine packet through a global
display-list cursor, and finally storing the mode in a global. The target loads the cursor once per packet pair
(`lw $v1, cursor`; `sw p+8`; `sw p+0x10`; four word stores), and most cases jump to one shared tail with the
packet words in `$a2`/`$a1`/`$a3`/`$a0` (jump2's cross-jumping).

m2c drafts the tails as labels the arms jump to, with carrier locals (`var_a1 = K1; var_a3 = K2; var_a0 = K3; goto
block_27;`), three labels chained into each other, and its usual stale cursor in the tail (`G += 8; M2C_FIELD(G, s32 *,
0) = ..; G += 0x10; M2C_FIELD(G, s32 *, 8) = ..`).

Judged with the app's judge (`fast_judge.py`, then `compile_and_diff`):

- m2c's draft: 19470. The saved best after 71 attempts by earlier agents and the permuter: 9000.
- The draft with every word store a struct member (`((Cmd *) p)->w0`), the cursor fixed and the gotos kept: 20195.
- Every arm writing its own two packets (tails copied, constants in place), but with m2c's `*(s32 *)(p + K)` stores:
  20920.
- Both: each arm writes `{ Gfx *_g = (Gfx *)(G++); _g->words.w0 = A; _g->words.w1 = B; }` per packet, no carrier
  locals, no labels: 0 at the first compile. `Gfx *_g = G; G = _g + 1;` is 0 too.

Why both: a store through a struct member (`MEM_IN_STRUCT_P`) cannot alias a scalar global in GCC 2.7.2's alias test, so
the cursor stays in `$v1` for the second packet; through `s32 *` every store makes cse reload it. And the arms must be
separate in the source for jump2 to merge them into the target's tail itself; written as gotos, the carriers take other
registers and the tail's layout differs.

The matched siblings in the same file (mode enable/disable writers) were already written with the SDK's
`gSPSetOtherMode(G++, ...)` macros: read the neighbours' C first. Library main's `gbi_stale_draft` and
`global_command_run` rewrite the isolated packets but not the labelled tails; `cross_jump_tail_copy` moves one cursor
step (18715). The tail copy with carrier substitution is on the repair list (1797983942-3c04).

The four scores are controlled (one source each, the same judge); that GCC's alias test is the reason is read from the
diff (the reload after each `s32 *` store), not from a dump. This is one function.
