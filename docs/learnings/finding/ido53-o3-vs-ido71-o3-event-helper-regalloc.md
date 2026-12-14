---
title: "IDO 5.3 -O3 vs IDO 7.1 -O3 on libultra event helpers: $t6/$t7 vs $a3/$t6 and no $a0 spill"
kind: finding
compiler: ido-5.3 -O3 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: verified
date: 2026-12-14
---

## Symptom

A short N64 libultra audio event helper (15 instructions, frame `0x28`, posting a 16-byte `ALEvent` struct with a `s16` second parameter) stalls under the project's default `ido-7.1 -O2` and even under `ido-7.1 -O3`:

- Target assembly:
  - `sw $ra, 0x14($sp)`
  - `sw $a1, 0x2c($sp)` (homes the narrow `s16` parameter `$a1`, without spilling `$a0`)
  - `move $t6, $a1` / `addiu $t7, $zero, 0xa` / `sh $t7, 0x18($sp)` / `sh $t6, 0x1c($sp)`
  - `addiu $a1, $sp, 0x18` / `addiu $a0, $a0, 0x48` / `jal alEvtqPostEvent` / `or $a2, $zero, $zero`
- Under `ido-7.1 -O3`, the exact same clean C emits the right frame (`0x28`), no `$a0` spill, and the right instruction sequence, **except** it allocates `$a3`/`$t6` instead of `$t6`/`$t7` (score 20: 4 regalloc diffs).
- Under `ido-5.3 -O2`, the exact same clean C allocates `$t6`/`$t7` identically to the target, **except** it emits an extra `sw $a0, 0x28($sp)` spill (score 110).
- Under `ido-5.3 -O3`, both differences vanish simultaneously: no `$a0` spill and `$t6`/`$t7` allocation (score **0**, byte-identical).

## Source change and measured results

Starting from the saved best (score 41 under `ido-7.1 -O2`, using a 6-byte struct + `s32 pad[1]` + `do { seqp = seqp_in; } while (0)` scaffolding after 198 attempts), replace the padded struct and scaffolding with the faithful 16-byte `ALEvent` struct and `s16` parameter:

```c
typedef struct {
    s16 type;
    s16 pad;
    s16 vol;
    s16 pad2;
    s32 pad3;
    s32 pad4;
} ALEvent;

void alSeqpSetVol(s32 seqp, s16 vol) {
    ALEvent evt;

    evt.type = 0xA;
    evt.vol = vol;
    alEvtqPostEvent(seqp + 0x48, &evt, 0);
}
```

Controlled 2x2 matrix on the exact same C source via `fast_judge.py` (flags `-mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712` with `-O2` vs `-O3`):

| Compiler | Flags | Score | Remaining diff |
| :--- | :--- | --: | :--- |
| `ido-7.1` | `-O2` | 130 | extra `sw $a0, 0x28($sp)` + 4 regalloc (`$a3`/`$t6` vs `$t6`/`$t7`) |
| `ido-7.1` | `-O3` | 20 | 4 regalloc (`$a3`/`$t6` vs `$t6`/`$t7`) |
| `ido-5.3` | `-O2` | 110 | extra `sw $a0, 0x28($sp)` |
| `ido-5.3` | `-O3` | **0** | byte-identical (confirmed in app via `suggest`) |

## Failed experiments not to repeat

- Reordering `evt.type` and `evt.vol`, adding `pad[1]`/`pad[2]` arrays, copying `seqp` or `vol` into locals, or widening `vol` to `s32` under `ido-7.1 -O2` or `ido-7.1 -O3`: none of these change IDO 7.1's `$a3`/`$t6` register preference into IDO 5.3's `$t6`/`$t7`.
- Probing `ido-5.3 -O2` alone can mislead you into thinking `ido-5.3` is wrong because of the extra `$a0` spill; `-O3` is what eliminates the unused `$a0` home store in libultra builds.

## Controlled vs one-function evidence

- **Controlled:** 2x2 compiler/optimization matrix (`ido-7.1`/`ido-5.3` x `-O2`/`-O3`) on identical clean C source with the app's exact judge.
- **One function:** verified on `alSeqpSetVol` (libultra audio) in an IDO 7.1 N64 project whose SDK archive was built with `ido-5.3 -O3`.
