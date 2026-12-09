---
title: sn64 particle trail ring index
kind: function
compiler: SN64 GCC 2.8.1 (sn-n64-281)
evidence: verified
date: 2026-12-09
---

What the function (or case) looked like and the exact compiler and flags:

An N64 game's 644-instruction particle update in an unrelocated overlay. It is a state switch, a sprite drawn with four
colours, then a trail drawn from a 15-entry ring buffer of positions as a strip of quads. The flags are
`-G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64 -mno-check-zero-division`. The target's `alpha /
trail->count` is a bare `divu` with no `bnez`/`break 7`, so this function alone was built without the divide check.
The flag was saved per function with `suggest`, together with the exact source.

The source change, and the measured result before and after (scores, the judge used):

The saved best was 11787 (220 real differing rows once rows that differ only in pool addresses are dropped). It
reached exact through these changes:
- The ring buffer is read as `trail->points[index]`, with `index++; if (index == 15) { index = 0; }`. The saved best
  stepped a byte-offset cursor beside the index and reset it inside a `do { } while (0)`. loop.c reduces
  `&trail->points[index]` to the target's pointer stepped by 12 and set back to `trail` at the wrap (`addiu $a2,
  $a2, 0xc` / `move $a2, $s2`). A user cursor is a biv of its own, which loop.c eliminates into offset givs and
  which outranks `trail` for a saved register. 48 rows to exact once the other edits were in. decomp-repair family
  `ring_cursor_index`.
- The four colours are written by `for (i = 0; i < 4; i++) { colors[i].r = colors[i].g = colors[i].b = ..; colors[i].a
  = ((u8 *)&alpha)[3]; }`. The saved best had a pointer walk to `colors + 4`, which made loop.c combine the `.a`
  store into a second pointer. 55 rows to exact. Family `local_array_walk_index`.
- The vertices are indexed as `vertices[i * 4 + k]`, and the quad counter is advanced in the for's step
  (`i++, vertexCount += 4`). A matched sibling of the function uses the same form.
- The order of the six spread updates inside the loop is `lower.x -= ; upper.x += ; lower.y -= ; upper.y += ;
  lower.z -= ; upper.z += ;`. The order before the loop is upper x, y, z, then lower x, y, z. Each order was found
  by trying every order.
- The float-to-unsigned conversion goes to a register local first (`shade = value; alpha = shade;`). Assigned
  straight to the address-taken `alpha`, it is stored from inside both arms of the fixuns expansion: 16 rows.
- `t = f(); D = t;` instead of `D = t = f();`, and float literals written inline (the pool holds one entry per use).

Failed experiments that would otherwise be repeated:

- Keeping the cursor but wrapping the reset in `do { } while (0)`: the wrapper only changes biv detection. loop.c's
  `basic_induction_var` takes a set to a constant as a biv "increment" only in a loop with no inner loop.
- Separate `point` and `cursor` pointers: the registers swap.
- A pointer `do { } while` over `colors`: it gives a separate giv for `.a`.

What is controlled evidence and what is one function:

This is one function, verified exact in the app (`get_function` summary: matched). The two families were checked on
it: each turns the source just before its edit into the exact source. On the original saved best,
`local_array_walk_index` alone takes 220 rows to 211. Possible scaffolding: the `shade` staging local before
`alpha`.
