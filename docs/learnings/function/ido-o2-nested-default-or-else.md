---
title: IDO 7.1 -O2 nested default-init if rewritten as negated || if/else emits beql delay-slot zeroing
kind: function
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: verified
date: 2026-12-21
---

## Function and compiler

- Project: `aero-fighters-assaul` (N64), function `func_802AFD20` (12 instructions, 48 bytes).
- Compiler/flags: `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`.
- Target assembly sets `$v1 = 1`, branches on `*(u8 *)(arg0 + 0x4E38) != 0` to `.L_ret1` (`jr $ra; andi $v0, $v1, 0xFF`), then loads `*(u8 *)(arg0 + 0x3627)` and emits `beql $t7, $zero, .L_ret0` with `or $v1, $zero, $zero` in its delay slot, followed by `.L_ret1`, an unreachable `or $v1, $zero, $zero`, and `.L_ret0` (`jr $ra; andi $v0, $v1, 0xFF`).
- That layout comes from IDO emitting two copies of the 2-instruction return epilogue (`.L_ret1` first, then `or $v1, $zero, $zero; jr $ra; andi $v0, $v1, 0xFF`), after which `as1` hoists `or $v1, $zero, $zero` into the `beql` delay slot and advances the branch target by 4 bytes.

## Source change and measured result

Saved best (score 600, `fast_judge.py` and app MCP judge):
```c
s32 func_802AFD20(void *arg0)
{
  s32 ret = 1;
  if (*(u8 *)((s8 *)arg0 + 0x4E38) == 0)
  {
    if (*(u8 *)((s8 *)arg0 + 0x3627) == 0)
    {
      ret = 0;
    }
  }
  return ret & 0xFF;
}
```

Matched C (score 0, verified byte-identical in the app):
```c
s32 func_802AFD20(void *arg0) {
    s32 ret;
    if (*(u8 *)((s8 *)arg0 + 0x4E38) != 0 || *(u8 *)((s8 *)arg0 + 0x3627) != 0) {
        ret = 1;
    } else {
        ret = 0;
    }
    return (char)ret;
}
```

Ablation with `fast_judge.py` on `func_802AFD20`:
- `s32 ret; if (a != 0 || b != 0) { ret = 1; } else { ret = 0; } return ret & 0xFF;` -> **0** (same as `return (char)ret;` and `return (u8)ret;`).
- `s32 ret = 1; if (a == 0) { if (b == 0) { ret = 0; } } return (char)ret;` -> **600** (return cast alone does not change branch layout).
- `s32 ret; if (a == 0 && b == 0) { ret = 0; } else { ret = 1; } return ret & 0xFF;` -> **515** (`&&` puts `ret = 0` in the fallthrough instead of the out-of-line `else` block).

## Failed experiments

Under `ido-7.1 -O2 -mips2` on `func_802AFD20`:
- `u8 ret; if (a != 0 || b != 0) { ret = 1; } else { ret = 0; } return ret;` -> **765** (`u8` local/return type alters the return sequence).
- Early-return forms (`if (a != 0 || b != 0) return ret & 0xFF; ret = 0; return ret & 0xFF;` and `u8` variant) -> **905**.
- `if (a == 0 && b == 0) { ret = 0; return ret & 0xFF; } return ret & 0xFF;` -> **770**.
- Explicit `goto` labels (`L1: return ret & 0xFF; L2: ret = 0; return ret & 0xFF;`) -> **905**.
- `if (a != 0) return 1; else if (b != 0) return 1; return 0;` -> **1385**.

## Scope of evidence

Single-function verified match on `aero-fighters-assaul/func_802AFD20` (matching the same `s32 ret; if (...) { ret = 1; } else { ret = 0; } return (char)ret;` idiom used by its matched neighbour `func_802AFD50`). Automated as Rust-only `decomp-repair` family `nested_default_or_else`.
