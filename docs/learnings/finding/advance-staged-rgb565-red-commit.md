---
title: Committing staged RGB565 red before the other channels
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-16
---

A projected quad base draw decodes one red component into a word local and copies it into a halfword before scaling. The candidate staged the red first and delayed the halfword copy while it decoded the remaining channels.

Moving the copy immediately after the staged red decode lowered the full-function link-and-compare score from 49,636 to 49,166. Both candidates used SN64 GCC 2.7.2 as0001 with `-G0 -mips3 -O2 -mgas -meb -mhard-float`, a `0x1E0` frame, and 11,819 instructions. Many earlier native draw instructions gained the target's S6/S7 allocation for a decoded shade and a fog alpha. The aligned instruction count rose from 9,880 to 9,924 with branch destinations normalized.

Using the shared red or green halfword elsewhere in the same projected path raised the score to 49,920 or 50,248, respectively. Removing pure scale wrappers for three channels at a time either tied the parent or slightly regressed.

The Rust fixture exercises the early copy and rejects effects, dependencies, an escaped destination and unrelated packed inputs. The linked result is an observation on one renderer.
