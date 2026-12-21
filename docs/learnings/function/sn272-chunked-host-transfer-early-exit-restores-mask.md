---
title: "SN's chunked host read and write (0x505, 0x606): the early exit restores the mask itself, the call in a one-shot scope"
kind: function
compiler: sn-n64-272-0006 -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-21
---

Two functions of about 50 instructions in many N64 games: they move a buffer to or from the development host in pieces of at
most 0x8000 bytes with interrupts off, through one command call (0x505 reads, 0x606 writes). Both stood at 60 under KMC
GCC 2.7.2 `-g` and at 100 under `sn-n64-272-0006` (see kmc-g-matches-hide-sn-gcc-272-0006.md), register rows only: the
total, the buffer, the file argument and the hoisted 0x8000 in each other's saved registers.

Exact (0 for both) as plain C with two features:

```c
mask = osDisableInt();
done = 0;
while (left != 0) {
    chunk = left;
    if (left > 0x8000) { chunk = 0x8000; }
    do { n = command(0x505, fd, chunk, 0); } while (0);
    if (n == 0) { osRestoreInt(mask); return done; }
    copy(HOST_BUFFER, buf, n);
    buf += n; left -= n; done += n;
}
osRestoreInt(mask);
return done;
```

- The early exit repeats the function's end instead of `break`. With `break`: 90. Hypothesis (the dump of
  the exact source was not read): the two copies are merged after register allocation, so the total and the mask get
  extra references that put them before the buffer.
- The one-shot scope gives the file argument the weight to be allocated before the hoisted 0x8000. Without it: 40. That
  the source had a macro there is a hypothesis; the scope is scaffolding until something shows it.

Controlled on the write: 64 combinations of the exit and of one-shot scopes on five statements; every exact one has
both features and no scope on the call that disables interrupts; scopes on the steps change nothing.

No new repair: `prove_chain.py --families all --max-judged 3500` from the saved best reaches 0 for both by
`fenced_update_after_call`, `run_weight_scope`, `local_weight_ladder` (100 -> 40 -> 20 -> 0). The default cap of 400
stops it at 20.
