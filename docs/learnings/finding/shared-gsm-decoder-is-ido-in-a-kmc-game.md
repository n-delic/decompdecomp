---
title: A shared GSM bit reader is IDO-built inside a KMC GCC game: take the donor game's compiler
kind: finding
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: verified
date: 2026-12-07
---

What the function (or case) looked like and the exact compiler and flags:

A 960-instruction GSM-style bit reader (`readAudioFrame`: a 32-bit word cursor, a `GETBITS(dst, n)` macro unpacking
eight log-area codes, then four subframes of lag/gain/grid/xmax and 13 three-bit pulses, then `decodeAudioSubframes`)
in an N64 game whose neighbours build with `gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g`. The target moves with
`or rd,rs,$zero` (SGI's), which no GCC here writes. Another N64 game had the same function matched under
`ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`.

The source change, and the measured result before and after (scores, the judge used):

The other game's matched C, with only its bzero-like callee renamed to the destination's `bzero` and the frame
argument typed `s32`: 99534 under the function's KMC profile, 0 under the IDO profile above (`fast_judge.py
--toolchain ido-7.1 --replace-flags=...`), applied with `suggest(compiler, flags, source)`. The saved best had been
71899 after 47 attempts under KMC; a closer IDO attempt (4019) was in the brief but nobody went back to the donor.

Failed experiments that would otherwise be repeated:

The app's same-name donor pass tried that donor more than 300 times, always under the destination's own compiler
(99634 each time, plus the bounded repairs): it never tried the donor game's settings. It does now
(`named_donors.their_compiler`, once per source and settings).

What is controlled evidence and what is one function:

One function, byte-identical in the app's judge. Library code shared between games (audio codecs, SDK helpers) keeps
the compiler it was built with, not the game's.
