---
title: A boot thread's cache, DMA and bzero calls name each segment address twice (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

An N64 game's worker thread entry (105 instructions, KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2`), the SDK sample's
shape: four `osCreateMesgQueue`, `scInit`, `osScAddClient`, then `osInvalICache(text, textEnd - text)`,
`osInvalDCache(data, dataEnd - data)`, `osPiStartDma(..., romStart, segStart, romEnd - romStart, &q)`,
`bzero(bss, bssEnd - bss)`, `osRecvMesg(&q, NULL, 1)` and the game's main. The target builds every segment address
afresh with `lui/addiu` at each call, and keeps only `gScheduler` and the DMA queue in `$s0` across calls (frame
0x50, `$s0`/`$s1` saved). Our draft, with one name per address, kept the code start, the data start and the bss start
in `$s0..$s2` across the calls (frame 0x58, `$s2`/`$s3` extra): 1903, or 1246 with the data start renamed.

The source change, and the measured result before and after (scores, the judge used):

The addresses were six linker symbols, three pairs sharing an address: the code segment's text start (the
`osInvalICache` start) and the segment start (the `osPiStartDma` destination); the text end (the ICache size) and the
data start (the DCache start); the data end (the DCache size) and the bss start (`bzero`'s start). GCC's cse shares a
`symbol_ref` across calls in one extended block, but two names are two `symbol_ref`s, so each call loads its own. Written
with a second automatic name per pair (`D_80053710` beside `func_80053710`, `data_800D23F0` beside `D_800D23F0`,
`D_800DD620` beside `gPakMutexQueue`; the judge resolves `D_`/`data_` names to their address), and with the
renamed callee (`func_8000DA80` is `osPiStartDma` now), the function was exact. Scores from `fast_judge.py`, confirmed by
the app: draft 1903; data pair 1246; then code pair alone 566, bss pair alone 680; all three 0. Each pair alone improves,
so a greedy chain gets there when each is offered.

What the library offers: `address_second_name` (in `address_alias_spelling`) renames a `D_xxxxxxxx` use (1903 -> 1246
here); decomp-repair rule `code_address_second_name` (#4250) renames a later `func_xxxxxxxx` use where the target builds
it twice (1246 -> 566). A game-named global (`gPakMutexQueue`) has no address in the source, header or listing, so no
repair can name its twin yet: repair request 1797887027-15ae asks for the app's symbol table to supply it.

Failed experiments that would otherwise be repeated:

None by hand. A previous agent's note had the right reading (the addresses are rematerialised, not held) but tried
fresh `(s32)&symbol` spellings of one name, which cse folds back into one register.

What is controlled evidence and what is one function:

One function. The cse reading (one `symbol_ref` per name) agrees with every score above but was not checked in the
dumps. Look for it in any SDK-style boot or overlay loader: cache invalidation, DMA and `bzero` over one segment.
