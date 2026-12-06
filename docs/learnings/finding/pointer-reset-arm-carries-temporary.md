---
title: A pointer an if-arm resets can carry the arm's integer temporary
kind: finding
compiler: SN64 GCC 2.8.1 -G0 -mips3 -O2 -mfp64
evidence: observation
date: 2026-12-02
---

A 1006-instruction N64 asset loader: `p = buf; if (!flag) { ...DMA...; size = (count * 0x28 + 0x17) >> 4 << 4;
dma(size); ...; flag = 1; p = buf; } strcpy(p, name);`. The target keeps `%hi(flag)` in a saved register across the
DMA calls and the size in the same register as `p` (`addiu $s0, $sp, 0x12c0` in the branch's delay slot, the size in
`$s0`, the pointer set again after the store); ours reloaded the high half and shifted every saved register.

Holding the size in `p` itself (`p = (u8 *) (size expression); dma((s32) p); ...; p = buf;`) gives one variable's webs,
and global.c then colours the size with the pointer's register: 3395 -> 2945, 2900 with the size's one-use temporary
folded in. decomp-repair `dead_pointer_arm_temp` offers it (the pointer's value is dead inside the arm; the temporary's
next mention after the arm assigns it).

Failed: a pointer local for the flag (`initFlag = &flag`), the flag held in the later-reused `void *` local, swapping
the NULL initialisations of the two pointer locals (3220/3230), reading the heap base earlier or later (3515/3591).
Not matched yet: the remaining rows are a saved-register rotation over the whole function (priorities 0.08/0.06/0.04).
One function; observation.
