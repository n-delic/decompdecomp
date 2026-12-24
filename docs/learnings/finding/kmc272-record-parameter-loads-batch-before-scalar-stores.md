---
title: state restore from a record parameter: member reads batch above scalar global stores
kind: finding
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: verified
date: 2026-12-24
---

A 118-instruction N64 state restore: a `s32 *` parameter copied out to scalar globals, camera and trail buffers and a
few adjacent global pairs and triples. The target loads runs of five or six words before the matching run of `sw` to
separate symbols.

The source change (app's judge): the parameter typed as a pointer to a record, every read a member of it
(`scalar = p->member`). Under GCC 2.7's `true_dependence` a member read through a varying address cannot alias a plain
scalar at a fixed address, so sched lifts the whole run of loads above the stores; `p[K]` reads are not in-struct and
stay between them. The block copies are one struct assignment each (`gCamera = p->camera;`), and the last pair of an
adjacent two-word destination is a struct copy, not two member reads (else the pair's loads join the run above).

Measured: saved best 4335 (`s32 *` indexing, do-while block loops); the same with struct assignments for the loops and
under `-g` 1760; the typed record 955; with the two-word pair as a struct copy 0 (`-g`; without it 160, one unfilled
delay slot before the end).

Failed experiments that would otherwise be repeated: replacing only the do-while copy loops with struct assignments,
keeping `p[K]` reads, gains nothing (4340).

One function; the dependence rule is the compiler's, see also
`sn272-list-head-in-a-struct-keeps-its-load-after-the-store`.
