---
title: KMC GCC 2.7.2 and IDO 5.3/7.1 built natively on Linux Arm compile the same objects as the x86 releases
kind: finding
compiler: GCC 2.7.2 (KMC), IDO 5.3, IDO 7.1
evidence: controlled
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

Not one function: a corpus. Every C file of the pinned ultralib source (445 files), compiled on Debian bookworm arm64
(Docker on Apple Silicon) with the native builds and on Debian bookworm amd64 (emulated) with the pinned Linux
releases, then compared object by object.
- KMC: decompals/mips-gcc-2.7.2 e6271f14 and mips-binutils-2.6 54514ded, built by `toolchains._build_gcc_kmc` and
  `_build_binutils_kmc` unchanged (the Apple Silicon recipe, `--host=i386-apple-darwin`, system clang 14). Flags
  `-G0 -mips3 -mgp32 -mfp32` with `-O2`, `-O1`, `-O3 -g` and `-O2 -mips2`.
- IDO: decompals/ido-static-recomp v1.2 built from its tag (`make setup; make VERSION=x RELEASE=1`, gcc 12). Flags
  `-mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul` with `-O2`, `-O1`, `-O2 -g3`, `-O3` and `-g`.

The source change, and the measured result before and after (scores, the judge used):

- KMC: 838 objects byte-identical, none different. Two files compiled only natively: the Intel build's known crash
  on variable-length arrays (the comment at `_build_gcc_kmc`).
- IDO 7.1: 1,400 objects; 840 byte-identical. The other 560 are exactly the `-g` and `-g3` ones, and their
  `.text`, `.data`, `.rodata`, `.sdata`, `.bss`, relocations and symbols are identical: what differs is debug data
  that changes from run to run on one machine too (two runs of the native build differ the same way).
- IDO 5.3: the same: 840 of 1,400 byte-identical, the other 560 exactly the `-g`/`-g3` ones, identical but for debug data.

Failed experiments that would otherwise be repeated:

- Building IDO with four make jobs in a 2 GB VM: gcc was killed compiling as1's recompiled C. Two jobs fit.

What is controlled evidence and what is one function:

Controlled: the same sources and flags on both builds, every object compared. Use it to trust the native builds on
an Arm cloud VM; a byte difference there is not the host.
