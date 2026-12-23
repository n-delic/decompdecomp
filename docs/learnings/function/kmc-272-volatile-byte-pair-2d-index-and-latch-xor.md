---
title: Volatile byte-pair arrays read as X[i][0], not X[i * 2], and a latch's XOR staged in its load temp (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags:

A 328-instruction N64 racing-game controller latch (KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2`, the project's own
profile). For each of four pads (`u16` counter): when its slot byte is -1 it clears the stick bytes and sets the
ranges to 70, else it reads the button word and stick bytes from `OSContPad[slot]`, widens each range by one when the
stick passes it, sets direction bits when the stick passes 0.8 of the range, ORs the newly pressed bits into one array
and stores the buttons in another. Then each player record copies its pad's values and two steering calls run. Every
stick or range access in the target reloads (`lbu; sll 24; sra 24`) and goes through `lui $at; addu $at, $at, $idx;
lbu %lo(X)($at)`, with no base in a register. The saved best was m2c's draft at 17757.

The source change, and the measured result before and after (scores, the judge used):

All with `fast_judge` (the app's judge), the last confirmed by `compile_and_diff` (matched):

- A typed rewrite: `OSContPad`-shaped record, a player record, `extern volatile u8 X[]` read as `(s8) X[i * 2]`: 15148.
- **The four stick/range arrays as `extern volatile u8 X[][2]`, read `X[i][0]`**: 4545. With `X[i * 2]` the address
  is expanded as `(plus (ashift i 1) X)`, which is not a legitimate address, so `X` gets a pseudo of its own and the
  loop pass hoists all four bases into `$t0..$t3` (the `.loop` dump: identical `symbol_ref` movables combined, savings
  3-4, "moved to"). With the 2-D subscript the offset reaches the address as a register, the address stays
  `(plus reg sym)` and there is nothing to hoist: the target's `%lo(X)($at)` rows.
- `X[i][0] = X[i][0] + 1;` for `X[i][0]++;`: 3140. On a volatile element `++` keeps the address in a register and
  reads the byte again after the store (`sb; lbu`).
- The pad record array `volatile` (the button `lhu` must stay before the next slot read): 1590.
- `t = gPadButtons[i];` read into a `u16` local before `D[i] |= (b ^ t) & b;`: 340.
- `extern volatile u16 gPadButtons[];` (a matched sibling declares it so): 40. Without it, reorg puts the loop's last
  store `sh $a2, ($a1)` in the closing `bnez`'s slot; the target keeps it out and fills a `bnel`'s slot with the loop
  top's `andi $a1, $s2, 0xffff`.
- `buttons = 0;` only in the `== -1` arm (the other arm assigns it): 5. prove_chain's `constant_init_into_both_arms`
  found 5 too, but with a dead copy in the other arm.
- `t = b ^ gPadButtons[i]; D[i] |= t & b;`: 0. GCC orders the commutative `and` by pseudo age: staged, the target's
  `and $v1, $v1, $a2`; inside the `|=`, `and $v1, $a2, $v1`. decomp-repair rule `xor_mask_staged_in_load_temp`.

Failed experiments that would otherwise be repeated:

- `*(X + i * 2)`: no better than `X[i * 2]` (no score: it failed to judge as written with the 1-D type).
- The `and` written `b & (b ^ t)`, `(t ^ b) & b`, `b & (t ^ b)` with the load temp: 5, 10, 10. `buttons` or `t` as
  `s32`/`u32`: 10 to 765. `D[i] = D[i] | ..`, `D[i] |= buttons & ~t`: 5, 205.
- The latch without a temporary, `D[i] |= (b ^ G[i]) & b;`, once `G` is volatile: 1250.
- `(s8) contSlot[i] < 0` for `== -1`: 705.

What is controlled evidence and what is one function:

One function; each step judged alone from the previous one. The loop-hoist explanation is read from the `.loop` and
`.rtl` dumps of the `X[i * 2]` source (passes.py), not from a controlled snippet.
