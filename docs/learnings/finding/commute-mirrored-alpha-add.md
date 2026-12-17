---
title: Putting the shifted component first in a mirrored alpha addition
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-17
---

A projected-quad renderer packed blue and alpha in a halfword. It added a
private mirrored byte to a shifted halfword kept in a scalar. Both operands
were reads with no side effects.

Putting the shifted component first in the source expression recovered the
target register for the alpha byte load, the shift result, the add, and the
final store. With `-G0 -mips3 -O2 -mgas -meb -mhard-float`, the isolated
linked score improved from 40,016 to 39,996. The blue halfword still loaded
from a different stack offset, and the frame remained 0x1d8 bytes.

The repair preserves both operands and excludes volatile inputs. The
register choices and score are specific to this renderer and compiler build.
