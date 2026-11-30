---
title: paired calculation staging across companion calls
kind: finding
compiler: SN64 GCC 2.8.1 (sn-n64-281) -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp32
evidence: observation
date: 2026-11-30
---

A 516-instruction N64 particle quad renderer computes two corner offsets in
pairs of trigonometry calls. The target keeps the first result of each pair
in the same saved register until it writes a stack slot. The candidate wrote
each result to its own spilled local immediately.

Computing each horizontal result into one shared scalar, then copying that
scalar to the corresponding horizontal offset after its companion calculation,
kept the call order and produced the target's staged stores. The linked judge
went from 2,127 to 1,462 with `-mfp32`. The live app saved the same structural
change from 2,377 to 1,707 under its active `-mfp64` profile. A clean version
without the unused declarations in that live attempt scored the same in
the isolated `-mfp32` judge.

Earlier, splitting the texture selector from the later rotated depth and
reordering ordinary width and height loads improved 2,267 to 2,127 under
`-mfp32`. The selector then used the target's argument register. Staging
only one result, writing the second result early, and forcing both offsets
through volatile stores all scored worse than the delayed shared scalar.

This is measured on one function. Register live ranges explain the change
in where the stores are placed, while the precise allocation priorities
are a hypothesis. The Rust repair `reuse_staged_paired_result` proposes the
combined staging for two nearby pairs with complementary call spellings.
The remaining gaps include size reloads across the trigonometry calls and
the ordering of the first vertex stores.
