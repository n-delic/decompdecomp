---
title: agbcc native arm64 build
kind: experiment
compiler: agbcc (pret/agbcc da598c1), old_agbcc, agbcc_arm
evidence: observation
date: 2026-12-02
---

What the function (or case) looked like and the exact compiler and flags: pret/agbcc has no macOS release. The
pinned source is built natively on Apple Silicon (`toolchains._build_agbcc`), unoptimised as its build.sh does:
`gcc/` (goals `old`, `normal`) with `-g -std=gnu11 -Werror-implicit-function-declaration`, `gcc_arm/` configured
for `--target=arm-elf --host=i386-linux-gnu` with `-g -std=gnu89`.

The source change, and the measured result before and after (scores, the judge used): 260 preprocessed files (zlib, the demo, files from GBA decomps
and a float/long long stress file) at `-mthumb-interwork` with -O0, -O1 and -O2, against pret's x86-64 Linux release
run in a VM. agbcc and old_agbcc: 699 of 699 successful compiles each gave identical assembly, and the other 81
failed on both. agbcc_arm: 699 identical, 78 failed on both, 3 differed, all the stress file: the high word of a
1e300 double constant. Both builds write a wrong word there (neither writes 0x7e37e43c), and not the same one: a
64-bit-host bug the release has too, wider than these three differences show: see
../finding/agbcc-arm-float-pool-words.md, which fixes it in the Mac build.

Failed experiments that would otherwise be repeated: `make -C gcc` with more than one job fails (objects need
`genrtl.h` before anything says so). agbcc (Thumb) has no `-quiet` option.

What is controlled evidence and what is one function: a comparison of assembly output over a sample, not a proof
for every input.
