---
title: SN GCC stages two global byte bases across field accesses
kind: function
compiler: SN GCC 2.8.1 (sn-n64-281) -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64
evidence: controlled
date: 2026-12-11
---

A 52-instruction N64 routine materializes one global base for
two word reads and a second global base for three word stores.
Each base also supplies an argument to a direct call. The draft
casts the loaded value of each global scalar to a pointer.
The target's relocations materialize the two symbol addresses,
so the scalar-to-array source correction changes the meaning
of those field accesses before any scheduling experiment.

| Source shape | SN GCC 2.8.1 | KMC GCC 2.7.2 |
| --- | ---: | ---: |
| Draft with scalar values cast to pointers | 410 | 1325 |
| Two byte-array declarations and direct field expressions | 2215 | 2440 |
| Stage the read base locally | 1260 | 2505 |
| Stage the write base locally | 955 | 2310 |
| Stage both bases through the existing address-local family | 0 | 2375 |
| Stage both bases in the handwritten match | 0 | 2375 |
| Stage both while preserving the types of explicit array addresses | 0 | |

The KMC control used `-G0 -mips3 -mgp32 -mfp32 -O2`.
Under the SN profile, direct byte-array field expressions encouraged
separate absolute relocations. Keeping each base in a local allowed
the compiler to reuse a base register for the fields and the call.
The pass responsible for this choice remains unverified.

A shared base relocation establishes the machine address and
displacements. It leaves the C layout and effective types to the
source's independent object evidence. Establish the declarations
before staging the addresses. An explicit `&array` has pointer-to-array
type even if an unprototyped call passes the same address for a
pointer to the first element. Preserve that type when replacing the
address with a local. An existing byte-pointer cast also fixes the
units of its displacement, so the local rewrite keeps that literal.
