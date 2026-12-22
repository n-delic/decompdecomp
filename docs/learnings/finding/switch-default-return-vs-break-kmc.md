---
title: A default arm's j to the code after the switch means break, not return (KMC GCC 2.7.2)
kind: finding
compiler: gcc-2.7.2-kmc
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A void N64 dispatcher: `switch` on a record's state (1, 2, 4, 5) followed by two shared calls, one guarded. The saved
best had `default: return;`. In the target the default's `j` goes to the shared calls after the switch, not to the
epilogue. Flags: `-G0 -mips3 -mgp32 -mfp32 -O2 -g` (`-g` added, as the matched neighbours have).

The source change, and the measured result before and after (scores, the judge used):

`default: return;` to `default: break;` (the app's judge): 460 -> 160 without `-g`, 300 -> 0 with it. `-g` alone on the
saved best: 460 -> 300. Family: `switch_arm_return_break` (decomp-repair 4549).

Failed experiments that would otherwise be repeated:

`prove_chain.py --families all` on the saved best with `-g` (400 of 412 children) found no improving step before the
rule had the default-arm site.

What is controlled evidence and what is one function:

One function.
