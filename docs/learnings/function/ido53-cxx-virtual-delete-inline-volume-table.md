---
title: IDO 5.3 C++ (cfront) virtual call + delete, inline float table getters, and 0.35 double literal
kind: function
compiler: ido-5.3-cxx -O2 -mips2 -G 0 -non_shared -Wab,-r4300_mul
evidence: verified
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:

`func_802A72E4` (`ProcessPause()`, 274 instructions) in `aero-fighters-assaul` (N64), built with `ido-5.3-cxx -O2 -mips2 -G 0 -non_shared -Wab,-r4300_mul` (project default is C `ido-7.1`).

1. **Compiler profile (`ido-5.3-cxx` vs `ido-7.1` / plain `ido-5.3`):** Under `ido-7.1`, `ido-7.1-ncc`, and `ido-6.0-tables4`, the saved best scored **624–636**. Under `ido-5.3` and `ido-5.3-cxx`, the same saved best dropped immediately to **384**.
2. **Real C++ virtual call + `delete` under `ido-5.3-cxx`:** In plain C under `ido-5.3`, raw vtable derefs on `*(void **)(arg0 + 0x65FC)` (slot `+0x50`/`+0x54`, then null-checked destructor slot `+8`/`+0xC` with arg `3`) swapped `$v0`/`$v1` (score **25**) or `$a0`/`$v1` (score **15**) unless propped up with a `do { } while (0)` fence that bloated the frame. Declaring `class Obj65FC` with `u8 pad[0x6C]; virtual ~Obj65FC(); ... virtual void v10();` and calling `(*(Obj65FC **)(arg0 + 0x65FC))->v10(); delete (*(Obj65FC **)(arg0 + 0x65FC));` under `ido-5.3-cxx` matched every register and `addu` operand order cleanly (0 regalloc diffs, **11** stack-only).
3. **Inline float table getters + double literal:** `D_80325E78` and `D_80325E94` are two identical 7-float tables `{0.0f, 0.15f, 0.3f, 0.45f, 0.66f, 0.85f, 1.0f}` (`W8` struct copies) and `D_80340D48` is the double literal `0.35`. Using two `static inline f32` getters (`getMusicVol1()` / `getMusicVol2()`) and `getMusicVol1() * 0.35` matched the `lwc1 $f0`, `ldc1 $f6`, `cvt.d.s $f4, $f0`, `mul.d $f8, $f4, $f6`, `cvt.s.d $f10, $f8`, `mfc1 $a1, $f10` sequence and `lwc1 $f0; mfc1 $a1, $f0` on the second call.
4. **Signatures, switch, and case-1 locals:** Dropping the bogus 2nd arg from `initSelectorTable(arg0 + 0x8F4)`, declaring `s32 getObjectSlot(void *, s32)` (fixing `sGameMode` `$v1` vs `$v0` after the call), writing `switch (*(u8 *)(arg0 + 0x8DD)) { case 0: break; case 1: ... }` (matching `beqz; nop; bne`), and declaring three used locals inside `case 1:` (`u8 *audio`, `void *slot`, `s32 modelId`, 12 bytes below `sp3C`, rounding locals from `0x84` to `0x90` and triggering the 4-byte pad at `0x28` + spill at `0x2C`) aligned all stack slots (`sp3C` `0x3C`, `sp58` `0x58`, `sp80` `0x80`, frame `0xC0`) to **0**.

The source change, and the measured result before and after (scores, the judge used):

Measured with `fast_judge.py` and applied via `suggest`:
- `ido-7.1` saved best: **624**
- `ido-5.3` / `ido-5.3-cxx` saved best: **384**
- `ido-5.3` + 1-arg `initSelectorTable`, `s32 getObjectSlot`, `0.35`, `switch`, `fv` local: **62 -> 25 -> 15**
- `ido-5.3-cxx` + `Obj65FC` virtual call & `delete` + `inline` volume getters: **11** (0 regalloc/insn/order diffs, uniform 16-byte stack shift)
- `ido-5.3-cxx` + 3 used locals (`audio`, `slot`, `modelId`) inside `case 1:`: **0** (byte-identical)

What is controlled evidence and what is one function:

One function (`func_802A72E4`), showing that when an IDO 5.3 N64 function has cfront-style virtual calls (`vptr` at an offset, `+8`/`+0xC` destructor with arg `3`), compiling real C++ syntax under `ido-5.3-cxx` resolves virtual-call register allocation and `this`-adjustment `addu` order without C scaffolding.
