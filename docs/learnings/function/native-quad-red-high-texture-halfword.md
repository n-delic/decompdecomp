---
title: Exchanging RGB565 red and a scaled high texture byte
kind: function
compiler: SN GCC 2.7.2 (N64)
evidence: observation
date: 2026-12-18
---

A MIPS N64 renderer used separate halfword temporaries for an RGB565 red channel and a texture coordinate formed from the high byte of a `u16` word. The profile was `sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float`.

Exchanging the producers and the corresponding consumers lowered the linked score from 25,456 to 25,446. The texture coordinate's shift and output store acquired the original register operands, and the frame stayed at 0x198 bytes. An independent compile and link reproduced every recorded instruction row.

The previously released rule handled the low-byte remainder in a related draw arm. The high-byte regression requires an in-scope unsigned halfword word and rejects signed, wider, and escaped inputs. The score change comes from one renderer function.
