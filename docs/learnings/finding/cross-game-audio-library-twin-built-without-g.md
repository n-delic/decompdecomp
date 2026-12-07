---
title: A shared audio library's voice allocator matches its other-game twin only without -g
kind: finding
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: controlled
date: 2026-12-07
---

What the function (or case) looked like and the exact compiler and flags:

A 359-instruction voice allocator in an N64 game's sound code (two group-list walks over a 0x1A0-byte voice
record array, then an unlink from a free list), whose project profile is `gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32
-O2 -g` like its game-code neighbours. The same function was already matched in another game that ships the same
sound library (its neighbours there are also byte-identical twins in two more games).

The source change, and the measured result before and after (scores, the judge used):

The other game's matched C, with only its symbol names mapped to this game's addresses, scored 320 under the
function's own profile (from a saved best of 6530 after 1257 attempts): the only rows were two unfilled delay
slots (the store before a `j`, and the epilogue's `addiu $sp` after `jr $ra`). Without `-g` it was exact
(`fast_judge.py --replace-flags`, then a `compiler_experiments` trial and `suggest`). Under KMC 2.7.2, `-g` keeps
reorg from filling those slots, so no source edit closes them.

Failed experiments that would otherwise be repeated:

None by hand; the 1257 earlier attempts were tuning m2c's draft under `-g`.

What is controlled evidence and what is one function:

Controlled: one source, two profiles, the app's judge. Rule to use: a function in a middleware library shared
across games (sound drivers, here) may have been built without the game's `-g`; when a twin's C leaves only
unfilled `j`/`jr` delay slots, try the profile without `-g` before editing source. Permuter gap: this is a
profile difference, not a source shape, so no decomp-repair family can reach it; the app's local match library
compiles a donor only under the destination's profile (`twins._attempt_twin`), so it should also try the donor's
recorded profile when that one is exact there.
