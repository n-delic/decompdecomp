---
title: Re-reading a stored vector coordinate across a call
kind: finding
compiler: sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
families: vector_field_reread_across_call
date: 2026-12-11
---

An N64 renderer writes three coordinates into a local vector, calls a
projection helper, then reloads the first coordinate from that vector's
stack slot. The machine draft kept a temporary copy from before the call
and used that copy in the subsequent subtraction.

Write the coordinate directly to the local vector and read it back for
the subtraction. Use a typed signed-word vector pointer for the camera
coordinates in the same block. The tested registry child reproduced the
hand edit's C on the saved renderer. The live judge went from 461,086 to
456,096 and the frame shrank from 0x2A0 to 0x1A8. The target frame was
0x190. Declaring the word vector before the three short vectors moved
its slot to 0x10 as in the target, taking the score to 454,190 and the
frame to 0x1A0.

Re-reading without typing the camera emitted a different instruction
schedule and scored 1,073,688. The camera type and re-read are offered
together. The unit tests cover the combined edit and refusal when the
temporary has another read. The scores and frame sizes are observations
from one routine.
