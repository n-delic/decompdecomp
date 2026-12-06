---
title: Reuse a halfword angle carrier for the initial scale and the row reload
kind: function
compiler: SN GCC 2.7.2 as0004
evidence: controlled
date: 2026-12-05
---

A 433-instruction N64 draw routine scaled a signed angle before storing it in a volatile halfword field. Each row loaded that field, sign-extended it, and converted the value to a float. The target kept the low halfword of the input and the later row reload in the same saved register.

The original saved score was 1845 under `sn-n64-272-0001 -G0 -mips3 -O1 -mgas -meb -mhard-float`. Under the matching `sn-n64-272-0001-as0004 -G0 -mips3 -O1 -mgas -meb -mhard-float` profile, a row-local angle scored 45. Reusing the parameter for that load and separating the scene pointer declaration scored 20. Staging the signed halfword conversion in an integer local scored 15. Expressing that conversion as unsigned left shift followed by signed right shift scored 10.

The exact source kept the original signed-word parameter and initialized a separate unsigned halfword carrier from it. It replaced the earlier scale shifts with the signed halfword multiplied by 4096. That product fits a signed word for every signed halfword. The existing volatile reload still runs once per row, and the final integer-to-float conversion uses the same signed low halfword. The Rust-only `reused_unsigned_halfword_angle` family reproduced 10 to 0 in an isolated linked replay. The saved-register effect of reusing the carrier remains a compiler hypothesis.
