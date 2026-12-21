---
title: IDO 5.3 C++ (cfront) inline getter negation emits lbu $v0 with andi $t7 + move $v0, $t7
kind: finding
compiler: ido-5.3-cxx -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-21
---

### Symptom and compiler/flags

A 6-instruction N64 leaf predicate (`isVehicleFlagClear` at `0x802E4544` in `aero-fighters-assaul`, sitting immediately after C++ constructor/destructor `func_802E429C` and `destroyVehicle`) assigned to `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712` had the target sequence:

```asm
lbu   $v0, 0x77C($a0)
sltu  $t6, $zero, $v0
sltiu $v0, $t6, 0x1
andi  $t7, $v0, 0xFF
jr    $ra
or    $v0, $t7, $zero
```

The defining fingerprint is the double boolean normalization (`sltu $t6, $zero, $v0` followed by `sltiu $v0, $t6, 1`) combined with `andi $t7, $v0, 0xFF; jr $ra; move $v0, $t7` while keeping `lbu` in `$v0`.

### Source change and measured results

Plain C cannot reproduce all 6 instructions and register assignments under any tested IDO C compiler:

| Source | Compiler (`-O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul`) | Score | Diff summary |
| :-- | :-- | --: | :-- |
| `return (u8)((*(u8 *)((s8 *)arg0 + 0x77C) != 0) == 0);` | `ido-7.1`, `ido-7.1-ncc`, `ido-6.0`, `mipspro-7.4.4` | **175** | Folds `andi $v0, $v0, 0xff` into `jr $ra` delay slot (5 insns) |
| `return (u8)((*(u8 *)((s8 *)arg0 + 0x77C) != 0) == 0);` | `ido-5.3`, `ido-5.2`, `ido-5.3-cxx` (`.c`) | **170** | `lbu $v0; sltu $t6`, but folds `andi $v0, $t7, 0xff` into `jr $ra` (5 insns) |
| `s32 t = (*(u8 *)((s8 *)arg0 + 0x77C) != 0); return (u8)(t == 0);` | `ido-5.3`, `ido-5.2`, `ido-5.3-cxx` (`.c`) | **10** | Exact 6-insn shape including `andi $t7, $v0, 0xff; jr $ra; move $v0, $t7`, but puts `lbu` in `$v1` instead of `$v0` |
| C++ `struct Vehicle` with inline `u8 isSet() { return flag; }` + `extern "C" u8 isVehicleFlagClear(Vehicle *v) { return !v->isSet(); }` | `ido-5.3-cxx` (`.cpp` -> cfront `usr/lib/CC`) | **0** | Byte-identical (also **0** with `int isSet() { return flag; }`) |

Exact matching source (applied per-function via `suggest` under `ido-5.3-cxx`):

```cpp
struct Vehicle {
    u8 pad[0x77C];
    u8 flag;
    u8 isSet() { return flag; }
};

extern "C" u8 isVehicleFlagClear(Vehicle *v) {
    return !v->isSet();
}
```

Note on `ido-5.3-cxx` invocation: `consoles/n64/irix.py` only selects cfront (`usr/lib/CC`) when the source compiles as C++ (`.cpp` fallback triggered by C++ syntax such as `struct` member functions and `extern "C"`). Plain C files passed to `ido-5.3-cxx` run `usr/lib/driver` (plain IDO 5.3 C) and stay at score 170/10.

### Failed experiments

- Under `ido-5.3 -O2/-O3` (plain C): `u8`/`s32`/`register`/`volatile` locals, pointer temporaries, declaration-order swaps, comma expressions (`__0 = (... != 0), !__0`), `^ 1`, `1 - t`, `?:`, `static` helpers at `-O3`, predecessor functions, `-mips1`/`-g3`/`-signed`/`-32` all stayed at **10** (`lbu $v1`), **125**, **170**, or worse.
- Under `ido-5.3-cxx -O2` (C++): `int isSet() { return flag != 0; }` with `return !v->isSet();` emitted an extra `sltu` (score **120**) while already placing `lbu` in `$v0` and emitting `andi $t8, $v0, 0xff; jr $ra; move $v0, $t8` — which directly revealed that `isSet()` returns `flag` rather than `flag != 0`.
- Under `ido-7.1 -O2` and `ido-7.1-ncc -O2`: `volatile u8` return, `volatile u8 *` load, and intermediate locals all scored **175–180**.

### Permuter coverage

No `decomp-repair` C family was added because the match requires switching the function's compiler to `ido-5.3-cxx` (`automatic=False`, IRIX VM) and writing C++ member-function + `extern "C"` syntax, which does not compile under plain C profiles (`ido-7.1`/`ido-5.3`).

### Scope of evidence

Controlled comparison across `ido-7.1`, `ido-7.1-ncc`, `ido-6.0`, `ido-5.3`, `ido-5.2`, `ido-5.3-cxx`, and `mipspro-7.4.4` on one 6-instruction N64 C++ leaf predicate (`isVehicleFlagClear`), verified exact (score **0**) in `fast_judge.py` and recorded matched in the running app via `suggest`.
