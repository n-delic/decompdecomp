---
title: Reconstructed SN64 GCC 2.7.2 (970404) built natively on Linux Arm compiles the same code as the x86 release
kind: finding
compiler: Reconstructed SN64 GCC 2.7.2 (970404)
evidence: controlled
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags:

Not one function: a corpus. Every C file of the pinned ultralib source (445 files, decompals/ultralib e24c836),
preprocessed and compiled to assembly with the reconstructed SN compiler (decompals/SN64-gcc 2c037f3, 2.7.2-970404)
built natively on Debian bookworm arm64 by `toolchains._build_sn64_gcc` unchanged (the macOS recipe: system clang 14,
`-O2 -fno-strict-aliasing`, the variadic prototypes and CONST_DOUBLE fixes), and with the pinned Linux x86 release
(`SN64-gcc-2.7.2-970404-linux.tar.gz`) on Debian bookworm amd64 (emulated). Flags `-G0 -mips3 -mgp32 -mfp32 -mgas
-meb -mhard-float` with `-O2`, `-O1`, `-O3 -g` and `-O0`.

The source change, and the measured result before and after (scores, the judge used):

1,780 assembly files from each build; all 1,780 identical except the banner comment naming the host C compiler
(`compiled by GNU C version ...`), which the assembler ignores. The installer's own check (`_check_sn64_gcc`) passed.

Failed experiments that would otherwise be repeated:

- The MIPS binutils it requires failed to build in a bare python image (`compress.lo`): it needs `zlib1g-dev`, as the
  offload image's compilers stage installs.

What is controlled evidence and what is one function:

Controlled: the same sources and flags on both builds, every output compared. Only this reconstructed build has
source; SN's proprietary builds (2.8.1 and the others) still run through wibo and need an x86 VM.
