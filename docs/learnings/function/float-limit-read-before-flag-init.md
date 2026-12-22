---
title: A float limit read into a local before the flag it clears is set, with constant stores between (KMC GCC 2.7.2 -g)
kind: function
compiler: KMC GCC 2.7.2 -O2 -g
evidence: verified
date: 2026-12-22
---

A 43-instruction N64 speed-state reset (`gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g`): a length scaled by a
literal, then a boolean `speed >= object->params->limit` stored among constant zero stores. The target reads
`lwc1 $f2, K($v0); addiu $v1, $zero, 1; sw $zero; c.le.s; ...; bc1t; sw $zero; move $v1, $zero`.

The source that matches reads the limit first:

```c
limit = obj->params->limit;
fast = 1;
obj->a = 0;
obj->b = 0;
obj->c = 0;
if (!(limit <= speed))
    fast = 0;
obj->fast = fast;
```

Measured with the app's judge (`fast_judge.py`), all under `-g`:

- the machine draft (limit read inside the `if`): 510; with record-member stores: 240;
- the draft with the limit hoisted: 135; hoisted limit and record stores: 0;
- `obj->fast = speed >= limit;`, a ternary and `if`/`else` without the hoist: 510-710 (the flag lands in `$v0`);
- with record members, the read written just after `fast = 1;` is also 0; after the zero stores it is 240 (the
  stores may alias the limit, so the load stays below them).

Under the project's `-O2` without `-g` the machine draft scored 880. decomp-repair
`float_limit_load_before_flag_init` (#4664) offers the hoist. One function; not confirmed in the compiler's source.
