---
title: Assign the byte initializer directly after splitting two mode tests
kind: function
compiler: SN GCC 2.7.2
evidence: controlled
date: 2026-12-05
---

An N64 update selected one of two byte tables while iterating over a range. The target used two separate branches for the two mode values that selected the same table. The exact source used an early goto from the first test into the second test's body. Both tests retained their original order and shared the same comparison.

The saved score went from 230 to 160 under `gcc-2.8.1-pm-sn-as -G0 -mips3 -mgp32 -mfp32 -O1`. The archived 160 source scored 1752 under the eventual matching profile, `sn-n64-272-0001 -G0 -mips3 -O1 -mgas -meb -mhard-float`. An alternate source with the split guards under that profile scored 22 and retained an eight-byte excess in its frame.

That source assigned a loaded byte plus two to an integer scratch and immediately copied the sum into a byte local. Writing the sum directly to the same byte local reduced the linked score from 22 to 0. Removing the one-shot wrapper around the switch alone retained 22. The submitted exact source made both changes, but the generated Rust-only `direct_narrow_frame_initializer` repair makes the verified scratch edit alone. The compiler's reason for the frame allocation remains a hypothesis.
