---
title: libultra functions of an IDO game need the library's own profile
kind: finding
compiler: IDO 5.3 / 7.1
evidence: observation
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:

One N64 game built with IDO 7.1 `-O2 -mips2`. About 28 `os*` / `__os*` controller pak, EEPROM and motor routines were
exact from the stock libultra reference C, with no source change, under one of:

- IDO 5.3 or IDO 7.1 `-O2 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`
  (the target has a `nop` after loads and no `beql` / `bnel`);
- IDO 5.3 `-O1 -mips2 -G 0 -non_shared -Xcpluscomm` (locals kept on the stack).

The source change, and the measured result before and after (scores, the judge used):

None. Only the per-function profile changed, judged by the linking judge. The app now tries these profiles on library
functions by itself (`consoles/n64/profile_probes.py`, `library`), in drafts under other profiles and the profile probe.

Failed experiments that would otherwise be repeated:

Agents found each profile by hand, one function at a time. `-mips1` cannot produce a branch-likely, so it is not tried
on a target that has one. Don't set a compiler range for these: the library's objects are mixed with the game's.

What is controlled evidence and what is one function:

The functions are a report from one game's matching session, not re-measured here. Controlled: a homemade routine built
under the `-mips1` and `-O1` profiles differs from the IDO 7.1 `-O2 -mips2` build, and the planned trials reproduce it
(`tests/test_libultra_profiles.py`, real compilers). The machine draft of a library routine is not the reference C: the
profile alone makes a match only for a draft or saved C that is already right.
