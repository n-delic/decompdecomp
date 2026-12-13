---
title: SN GCC 2.7.2 schedules mirrored byte defaults with surrounding setup
kind: finding
compiler: SN GCC 2.7.2 (sn-n64-272-0001) -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-13
---

Two branches of a Nintendo 64 renderer initialize opacity bytes in both scalar locals and single-byte records. Later code uses both forms. In the tested branch bodies the locals and records are private, and the default pairs can cross independent local assignments without changing rendering.

Move the first scalar assignment and its record copy together to just after the second byte's pair in both branches. The linked app judge score went from 70,116 to 70,112. Then move the second pair ahead of a separate opacity assignment in the first branch. The score reached 70,107. Both edits keep the scalar write before its copy and keep each write in its original branch.

The production Rust repair `stage_mirrored_byte_defaults_in_peer_arms` reproduced both candidate sources. The tests reject crossed reads and writes, escaping storage, and overlapping moves. A nearby alternative that changed which mirror was initialized first in a peer branch regressed. A three-way merge also produced a lower scratch score by duplicating a pair. A source audit rejected that result before submission.

The two edits were judged individually on the same target and compiler profile. They show that the placement of genuine byte defaults can affect the linked result on this renderer. The final score is nonzero. The relative roles of allocation and scheduling were not isolated.
