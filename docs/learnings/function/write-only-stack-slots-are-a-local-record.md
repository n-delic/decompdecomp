---
title: Write-only stack slots are a local record
kind: function
compiler: sn-n64-281 -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64
evidence: verified
date: 2026-12-14
---

What the function (or case) looked like and the exact compiler and flags:

A 169-instruction N64 function (SN 2.8.1, flags above) that fills two output strings from a record and a
switch. The target has `sw $v0, 0x10($sp)` before `*out = table[i]` and `sw $a1, 0x14($sp)` in `strcpy`'s delay
slot; nothing ever loads 0x10 or 0x14. The saved best (score 270) had no stores there and a phantom
`{ long long phantom_wide = temp_v0; }` padding the frame to 0x28.

The source change, and the measured result before and after (scores, the judge used):

1. Route both loaded values through one local record and drop the phantom:
   `struct { M2C_UNK *sel; const char *name; } loc; loc.sel = *(...); *arg1 = loc.sel;` and
   `loc.name = *(...); strcpy(arg3, loc.name);`. 270 -> 10 (fast_judge). The record is memory, so the stores stay
   (no dead-store deletion of an addressable local at -O2), while cse forwards the stored register to the reads.
2. Split the reused `temp_v0` / `temp_v1` by phase (`normalized_phase_chain`): 10 -> 0, confirmed by the app.

decomp-repair family `write_only_stack_record` emits steps 1+2 as one child from the saved best (child scored 0).

Failed experiments that would otherwise be repeated:

- `volatile` locals: the stores appear but each is read back (`lw` after `sw`): 475.
- `(void)&local;` to make scalars addressable: no stores, frame 0x20: worse.
- Switching on `field_44` directly instead of the temp: 15.

What is controlled evidence and what is one function:

One function. The "write-only `sw` to `N($sp)` of a scratch register = member of a local record" reading is a
hypothesis about flow.c, not read from the compiler source.
