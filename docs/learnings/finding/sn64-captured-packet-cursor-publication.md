---
title: SN GCC 2.7.2 schedules packet writes around cursor publication
kind: finding
compiler: SN GCC 2.7.2 (sn-n64-272-0001) -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-13
---

Several branches in a Nintendo 64 renderer capture a command pointer, advance the private cursor one record backward, write two 32-bit words through the captured pointer, and publish that pointer in a separate global. Some branches copy a bucket index between the command writes. The pointer object and the command storage are distinct, and the crossed statements neither access the published pointer nor call another function.

Move the pointer publication to immediately after the local capture. Four successive changes to groups of similar packet blocks lowered the linked app judge score from 70,107 to 69,912, 69,327, 69,132, and 68,352. The private judge measured the same improvement at each step. The production Rust repair `stage_packet_append_cursor` reproduced all four candidate sources. The final candidate still had 11,788 instructions against a target of 11,875.

Publishing after the cursor step or between the words tied the baseline on several groups. Moving publication for a separate quad command above its preceding packet's words also tied. Computing that next pointer before the preceding cursor step increased the private score from 68,172 to 76,202. These comparisons concern an intermediate renderer candidate and leave its register allocation and scheduling effects unresolved.
