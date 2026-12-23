---
title: IDO 7.1 NCC: else-if on one byte as a switch, one record-member read among same-address reads, empty if on a global fixes the lui register
kind: function
compiler: ido-7.1-ncc -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: verified
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags:

A 73-instruction N64 state handler on a huge object (a byte state at +0xEDB6, a float timer at +0xEDB8, `$sp` frame 0x38), `ido-7.1-ncc -O2 -mips2` (project default `ido-7.1` was 2232 with `arg0 += 0x7FFF` scaffolding). Target: `beq A; beql C; b end`, the A arm placed before the C arm, the timer compare read as `lui 1; addu; lwc1 -0x1248`, the tail as `ori 0x8000; addu; lwc1 0x6db8`.

The source change, and the measured result before and after (scores, the judge used):

1. `ido-7.1-ncc` with plain `arg0[0xEDB6]` / `*(f32 *)(arg0 + 0xEDB8)`: 2232 -> 1905.
2. `if (st == 0xA) {..} else if (st == 0xC) {..}` as `switch (arg0[0xEDB6]) { case 0xA: ..break; case 0xC: ..break; }`: layout right, 875 -> 91 together with 3.
3. The compare read written as a record member (`((R *)arg0)->timer`, `typedef struct { u8 pad0[0xEDB8]; f32 timer; } R;`) while the tail stays `*(f32 *)(arg0 + 0xEDB8)`: uopt otherwise merges all reads into one hoisted `ori/addu` base (2615 -> 675).
4. `initMirroredPodPair(s)` with one parameter: s then prefers `$a1` (its later use) and is copied to `$a0` (91 -> 12). Inline `*(u8 **)(arg0 + 0x14) + 0x6D0` for the first call's argument and the sum as `8A4 + 8A0 + 89C`: 12 -> 2.
5. The last two rows (`lui $v0, %hi(sGameMode)` where ours used `$a0`): an empty `if (sGameMode) {}` before `setModeFlagBit(sGameMode);` took 10 -> 0 (EXACT, applied with suggest). Staging `u8 stage = sGameMode` fixed the register but flipped the spill slots (2).

Failed experiments that would otherwise be repeated:

`(u8)`/`(s32)`/`+ 0` casts on the global argument (10), `== 0` empty test (10), goto-shaped dispatch (same CFG but `bnel`/`b` layout, 675), dead leading statements and extra locals to move the `s` spill slot (2 or a larger frame), prove_chain over all families from the score-2 source (nothing).

What is controlled evidence and what is one function:

One function; each step measured on the app's judge. The switch, member-read and empty-if steps are queued as repair request 1797995969-8077.
