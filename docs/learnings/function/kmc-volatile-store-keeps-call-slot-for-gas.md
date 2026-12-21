---
title: A store gas put in a call's delay slot was volatile, written as a volatile struct member (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:

A 66-instruction N64 message-queue handshake (KMC GCC 2.7.2, `-G0 -mips3 -mgp32 -mfp32 -O2`): it sets a flag, sends a
message, clears a byte flag in a global record, receives once without blocking, once blocking, drains the queue, then
sets flags and calls four subsystem resets. The saved best scored 60. Its only difference was where the flag clear sat
around the first non-blocking receive:

    target: addu $a2, $zero, $zero; lui $at, %hi(G + 0x10); jal osRecvMesg; sb $zero, %lo(G + 0x10)($at)
    ours:   jal osRecvMesg; addu $a2, $zero, $zero; lui $at, %hi(G + 0x10); sb $zero, %lo(G + 0x10)($at)

The `lui $at` before the `jal` is the sign: under `-G0` the store is one two-word RTL insn (a macro), which can never be
a delay-slot insn. So reorg left the call's slot empty and gas (reorder mode) swapped the store's second word into it.

The source change, and the measured result before and after (scores, the judge used):

The store goes before the call and is volatile. reorg.c's `fill_simple_delay_slots` scans backwards from the call:
it skips the two-word store and takes `move $a2, $zero` above it, unless the skipped store is volatile
(`resource_conflicts_p` makes any resource set holding a volatile memory reference conflict with everything).

    *(s8 *)(&G + 0x10) = 0;                               /* store first, plain: 180 (reorg takes the $a2 move) */
    *(volatile s8 *)(&G + 0x10) = 0;                      /* 255: the address is materialised in $v0 */
    ((volatile s8 *)&G)[0x10] = 0;                        /* 255, the same */
    ((struct { s8 pad[0x10]; volatile s8 f; } *)&G)->f = 0;   /* 0 */

A typed `extern` record with a `volatile u8` at 0x10 (the same byte also written `= 1` later, plain) matched as well,
and that is the source the app recorded (fast_judge and the app's `compile_and_diff`, byte-identical). m2c's
`do { osRecvMesg(...); } while (0);` fence around the call goes with it.

decomp-repair rule `call_slot_volatile_offset_store` (PR #4028) proposes the struct-cast form from the saved best (its
child scores 0), gated on `lui $at, %hi(G + K)` / `jal f` / `s[bhw] ..., %lo(G + K)($at)` in the target.

Failed experiments that would otherwise be repeated:

- Moving the store above the call without `volatile`: 180 (worse than the fenced best's 60).
- Volatile through a pointer cast of `&G + K`: 255; the constant address ends up in a register, so the store is
  `sb $zero, 0($v0)`. Only a member reference of a volatile-qualified field keeps the `lui $at` / `%lo` form.
- The store as the call's third argument (`f(q, m, (*(s8 *)(&G + 0x10) = 0))`), with and without the fence: 180.

What is controlled evidence and what is one function:

One function. The reorg rule (a volatile skipped insn stops the backward scan) is read from reorg.c in the toolchain's
source and matches `reorg_volatile_slot_block`'s finding for a branch slot. Why a volatile pointer-cast store gets its
address in a register while a volatile struct member does not is not traced (hypothesis: combine leaves insns with
volatile memory alone, so the address computed by expand isn't folded back into the mem).
