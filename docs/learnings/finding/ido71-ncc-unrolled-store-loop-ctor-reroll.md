---
title: IDO 7.1 NCC C++ constructor 4x-unrolled store loop reroll and void * base/member ctor return types (180 -> 0)
kind: finding
compiler: ido-7.1-ncc -O2 -mips2 -G 0 -non_shared -Wab,-r4300_mul
evidence: verified
date: 2026-12-18
families: ido_unrolled_store_loop
---

### Symptom and compiler

`func_80311A44` in `aero-fighters-assaul` (N64, 48 instructions, originally tracked under the project default `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`).

The function is a C++ constructor (`if ((arg0 != NULL) || ((arg0 = SystemHeap_Malloc(0x380)) != NULL))`) that calls a base constructor (`func_803172C4(arg0)`), stores a vtable pointer (`&D_80346EA0` at `0x1A0`), calls a member constructor (`func_802D3CB0(arg0 + 0x1A4)`), runs a 7-iteration initialization loop (`0x290`, `0x2AC`, `0x2C8`), runs a 27-iteration `0xFFFF` store loop (`0x304..0x36F`, unrolled 4x as 3 prologue stores plus a 6-iteration 4-store loop with `addiu $v1, $v1, 0x10` in the `bne` delay slot), and stores `0xFFFF` at `0x280`.

The saved best stalled at score **180** (16 regalloc diffs swapping `$v0` (`0xFFFF`) and `$a0` (`i`), plus 1 extra `beq` from `while (1) { if (i != 0x1B) ... }`) under `ido-7.1 -O2`:
- Re-rolling `for (i = 0; i < 27; i++)` under C `ido-7.1 -O2` (and `ido-5.3 -O2`) unrolled by 4 but scheduled `sw $a0, 0x2f4($v1)` into the `bne` delay slot instead of `addiu $v1, $v1, 0x10` (score **635**).
- Re-rolling `for (i = 0; i < 7; i++)` under C `ido-7.1 -O2` unrolled the 7-iteration loop (score **1490**).

### Source change and measured result

All scores measured with `fast_judge.py` and confirmed byte-identical (`score 0`) in the live app via `suggest` (`get_function(section="summary")` = `matched; 48 instructions; saved historical score 0`):

| Variant | Compiler & Flags | Score | Diff summary |
| --- | --- | ---: | --- |
| Saved `best.c` (unrolled `while (1)` + `do-while`, `void` ctors) | `ido-7.1 -O2` | 180 | 16 regalloc (`$v0`/`$a0` swap) + 1 extra `beq` |
| `best.c` + `extern "C"` + `(u8 *)` cast (`cand14.c`) | `ido-7.1-ncc -O2` | 180 | 16 regalloc + 1 extra `beq` |
| Reroll loop 2 (`for (i = 0; i < 27; i++)`), keep loop 1 `do-while`, `void` ctors (`cand10.c`) | `ido-7.1-ncc -O2` | 80 | 16 regalloc only (`$v0`/`$a0` swap); all 48 insns exact |
| Reroll both loops (`for (i = 0; i < 7; i++)` + `for (i = 0; i < 27; i++)`), `void` ctors (`cand11.c`) | `ido-7.1-ncc -O2` | 110 | 22 regalloc only (`$v0=p, $v1=i, $a0=0xFFFF`) |
| Reroll loop 2 only + `void *` ctor externs (`v2.c`) | `ido-7.1-ncc -O2` | 115 | 23 regalloc only |
| Reroll both loops sharing `s32 i` + `void *` ctor externs (`func_803172C4`, `func_802D3CB0`) (`x1.c`) | `ido-7.1-ncc -O2` | **0** | **Byte-identical** (zero scaffolding) |

```c
#ifdef __cplusplus
extern "C" {
#endif
extern void *func_802C676C(s32);
extern void *func_802D3CB0(void *);
extern void *func_803172C4(void *);
extern s32 D_80346EA0;
extern void *SystemHeap_Malloc(s32);

void *func_80311A44(u8 *arg0) {
    s32 i;

    if ((arg0 != NULL) || ((arg0 = (u8 *)SystemHeap_Malloc(0x380)) != NULL)) {
        func_803172C4(arg0);
        *(s32 *)(arg0 + 0x1A0) = (s32)&D_80346EA0;
        func_802D3CB0(arg0 + 0x1A4);
        for (i = 0; i < 7; i++) {
            *(s32 *)(arg0 + 0x290 + i * 4) = 0xFFFF;
            *(f32 *)(arg0 + 0x2AC + i * 4) = 0.0f;
            *(f32 *)(arg0 + 0x2C8 + i * 4) = 0.0f;
        }
        for (i = 0; i < 27; i++) {
            *(s32 *)(arg0 + 0x304 + i * 4) = 0xFFFF;
        }
        *(s32 *)(arg0 + 0x280) = 0xFFFF;
    }
    return arg0;
}
#ifdef __cplusplus
}
#endif
```

Hypothesis (not confirmed in compiler source): under `ido-7.1-ncc` (`edgcpfe`), declaring `func_803172C4` and `func_802D3CB0` with their true `void *` constructor return type marks `$v0` as defined by the call immediately before the loops, shifting `uopt`'s coloring so `0xFFFF` takes `$v0`, the strength-reduced cursor takes `$v1`, and the shared counter `i` takes `$a0`. Compiling an actual C++ `Derived::Derived()` constructor with `ido-7.1-ncc` emits the identical instruction sequence and register allocation.

### Failed experiments

- Under `ido-7.1 -O2`:
  - Reroll loop 2 only (`cand1.c`): **635** (`sw $a0, 0x2f4($v1)` in `bne` delay slot).
  - Reroll both loops (`cand2.c`, struct `cand3.c`): **1490** (unrolls loop 1).
  - Replace `while (1)` with `do { ... } while (i != 0x1B)` (`cand4.c`): **2765** (fully unrolls loop 2 into 27 stores and moves `arg0` from `$a2` to `$a1`).
  - Separate `s32 i; s32 j;` (`cand7.c`, `cand8.c`, `cand9.c`): **3560–4355** (fully unrolls loop 1).
- Under `ido-5.3 -O2`: `cand1.c` **635**, `cand2.c`/`cand3.c` **1490**.
- Under `ido-7.1-ncc -O2`:
  - Separate `s32 i; s32 j;` (`w1.c`–`w4.c`, `w6.c`, `cand13.c`): **3130–3380** (fully unrolls loop 1; both loops must share `s32 i`).
  - `s32 val = 0xFFFF;`, `u32 i;`, `u8 *p; s32 i;` declaration reorder (`v1.c`, `v4.c`, `x2.c`): **80** (identical to `cand10.c`).
  - `-mips1`: **240–270**; `-O2 -g3`: **455–485**; `-O3`: **80–110**.

### Scope of evidence

Single function (`func_80311A44` in `aero-fighters-assaul`) with controlled ablations across `ido-7.1`, `ido-5.3`, and `ido-7.1-ncc`, corroborated by compiling a full C++ `Derived::Derived()` constructor with `ido-7.1-ncc`. Added Rust-only `decomp-repair` family `ido_unrolled_store_loop`.
