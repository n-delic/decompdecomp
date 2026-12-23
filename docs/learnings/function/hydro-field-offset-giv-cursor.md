---
title: A second cursor at a field offset is a giv: walk a typed record pointer beside the counter
kind: function
compiler: KMC GCC 2.7.2 -O2 -g
evidence: verified
date: 2026-12-23
---

A 94-instruction loop over 14 records of 0x60 bytes, dispatching on a type member to three calls. The target keeps
two stepped pointers, `$s1` at the record and `$s0` = `$s1 + 0x38`, and reads members as negative offsets from `$s0`.
The draft wrote both as `char *` cursors. Flags: `-G0 -mips3 -mgp32 -mfp32 -O2 -g`.

The exact source (judge 0) has one typed pointer: `e = T; for (i = 0; i < 14; i++, e++) { if (e->active) switch
(e->type) { case 0: ... case 1: ... case 2: ... } }`. The compiler makes the `+0x38` cursor itself.

Measured: two `char *` cursors with an if ladder 5163; the typed pointer with the ladder kept 2390; with a
`do { } while` instead of the `for` 405; all three edits 0 (`-O2` without `-g` 160).

Failed: indexing `T[i].m` at each use (13571 with `-g`, 13731 without).

One function; not a general rule.
