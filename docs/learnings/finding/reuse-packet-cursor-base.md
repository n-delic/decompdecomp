---
title: Reuse the packet base through paired writes
kind: finding
compiler: sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
families: inline_pointer_step_helper_reuse_base
date: 2026-12-12
---

In a large N64 renderer, paired display-list writes copied a packet
address to a typed cursor in a block. Some blocks stepped that copy
through an inline helper that accepted its address. Other blocks used
typed post-decrement directly. The target advanced the packet base itself
between writes, while the draft often stored to fixed offsets from it.

Updating the original cursor through the address-taking blocks moved the
linked score from 221,484 to 209,875. Reusing it in the direct
post-decrement blocks too reached 203,483. Using a typed cast before
each decrement preserved the packet stride and allowed the original base
to be restored at scope exit. Saving and restoring the base in C produced
the same 203,483 score as dropping the save on this function.
