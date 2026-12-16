---
title: Publishing the scaled halfword before its signed clamp
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-16
---

A projected-triangle renderer scaled a blue channel, then chose either the
narrowed quotient or 255 with a ternary on its signed halfword value. The
full-scale bypass already copied the raw blue into the destination.

Writing the narrowed quotient to the existing private unsigned halfword
and conditionally replacing it with 255 preserved the original signed
comparison. With `-G0 -mips3 -O2 -mgas -meb -mhard-float`, the isolated linked
judge improved from 40,824 to 40,616. The quotient register and branch
sequence matched the target in that clamp. Both halfword stores still
used a different stack offset, and the frame stayed at 0x1d8 bytes.

An earlier separate result that lacked a value on the full-scale bypass
was invalid. The observed score is specific to this renderer and compiler
build. The repair tests cover the private destination, signed comparison
and preservation of the bypass.
