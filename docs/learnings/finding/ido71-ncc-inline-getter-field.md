---
title: IDO 7.1 NCC inline getter avoids $t8 register burn without shifting CSE spills
kind: finding
compiler: ido-7.1-ncc -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: verified
date: 2026-12-21
families: [cpp_inline_getter_field]
---

## Case

`aero-fighters-assaul/func_802FD264` (`updateShadowObj`, 103 instructions, N64) had a saved `ido-7.1` m2c best at score `521`. Its body performs a C++ virtual call (`arg1->obj->v1(arg0->mtx1)` via vtable offset `0xD8`, slot `2` at `0x10`/`0x14`), a boolean ternary (`arg0->a8 = (arg0->height < 0.0f) ? 0 : 1;`), a float clamp (`[0.0f, D_80344968]`), and a second ternary (`sp44 += (arg0->height <= 3.0f) ? (arg0->height * 0.5f) : 3.0f;`).

Rewriting to clean C under `ido-7.1` reached score **5** (103/103 instructions and all registers exact, only `sw/lw $a0, 0x34($sp)` vs target `0x38($sp)`). Switching to `ido-7.1-ncc` with a real C++ `virtual void v1(f32 *mtx);` and plain ternary eliminated the `u8 *p` local needed for the vtable call and matched the exact stack frame (`-0x50`) and CSE spill (`0x38($sp)`), leaving only 12 regalloc rows (`score 60`):

- With `arg0->p = gSlotBase; if (arg0->a9 != 0 && arg0->p->flag != 0)`: IDO uopt CSE'd `arg0->p` with `$t6` but burned temporary register `$t8`, shifting `lbu $t8, 0x716c($t6)` to `$t9` and every following `$t` temporary up by +1 (`score 60`, `0x38($sp)` exact).
- With a local `Stage *p = arg0->p; if (arg0->a9 != 0 && p->flag != 0)`: `$t8` matched, but `p` reserved a 4-byte stack home at `0x40($sp)`, pushing the CSE spill of `arg0->mtx1` / `arg0->mtx0` down from `0x38($sp)` to `0x34($sp)` (`score 5`).

## Source change and measured result

Adding an `inline` getter on the pointee struct and calling it in the guard:

```cpp
struct Stage {
    u8 pad[0x716C];
    u8 flag;
    inline u8 getFlag() { return flag; }
};
...
    arg0->p = gSlotBase;
    if (arg0->a9 != 0 && arg0->p->getFlag() != 0) {
```

avoids both the extra `$t8` temporary burn and the 4-byte local stack-home reservation (hypothesis: IDO 7.1 NCC binds `this` during inlining without allocating a user-local frame slot or a separate field-load temporary; unconfirmed in proprietary IDO source):

- `ido-7.1` saved best -> clean C with `u8 *p` reused + field-clamp PRE reload: **521 -> 5** (`fast_judge.py` and app `compile_and_diff`).
- `ido-7.1-ncc` with `virtual void v1(f32 *)` + `arg0->p->flag != 0`: **60** (exact `-0x50` frame and `0x38($sp)` spill, 12 `$t` regalloc diffs).
- `ido-7.1-ncc` with `inline u8 Stage::getFlag()`: **60 -> 0** (byte-identical exact match, applied per-function via `suggest` and verified `matched` score `0`).
- Automated as the Rust-only `decomp-repair` family `cpp_inline_getter_field` (RetroReversing/decomp-repair#3803).

## Failed experiments that would otherwise be repeated

- Plain `arg0->p->flag`, `*(arg0->p + 0x716C)`, nested `if`, early `return`, and `Stage *&p = arg0->p`: all kept `lbu $t9` (**60–65**).
- Reading `gSlotBase->flag` directly (even with `extern u8 * const gSlotBase`): IDO hoisted `&gSlotBase` into `$v0` and reloaded it (**670–680**).
- Replacing either ternary with `if`/`else` locals or disjoint `{ }` blocks under `ido-7.1` / `ido-7.1-ncc`: each ternary or `if`/`else` local kept the same 4-byte slot (**5**), while removing either ternary moved `sw $a0` to `0x38($sp)`.

## Scope

One 103-instruction N64 C++ function (`aero-fighters-assaul/func_802FD264`) verified byte-identical in `fast_judge.py` and the live app (`ido-7.1-ncc -O2`). The `cpp_inline_getter_field` family generalizes to any C++ candidate with chained `obj->ptr->field` reads on a struct-defined pointee.
