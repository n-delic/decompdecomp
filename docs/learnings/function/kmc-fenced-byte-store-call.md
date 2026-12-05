---
title: Keep one late base for byte stores around a nested call
kind: function
compiler: KMC GCC 2.7.2
evidence: verified
date: 2026-12-05
---

A 48-instruction N64 function cleared a byte before calling a helper to obtain an argument for a second call. The second call took a displaced pointer into the same byte array, and a later call's delay slot stored a nonzero byte at the cleared address. The saved C put the volatile zero store after the nested call and spelled each pointer with the global array name.

The exact profile was `gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O1 -g`. Stage the array base with `do { base = array; } while (0);` before the zero store. Clear the byte before evaluating the nested call, and use the late base for both stores and the outer call's pointer argument. Earlier references to the array stay direct.

The linked judge improved from 60 to 0. Reordering the zero store alone scored 250. An unfenced local scored 650. Using the fenced base for both stores without routing the call pointer through it scored 250. Using it for the zero store and call without routing the nonzero store scored 400. The Rust-only `fenced_byte_store_call` family reproduced 0 in an isolated replay. The apparent scheduling effect of the source fence remains a hypothesis.
