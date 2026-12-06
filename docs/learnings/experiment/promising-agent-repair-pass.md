---
title: Automatic agent repairs on promising compiles
kind: experiment
compiler: gcc-2.7.2-kmc -O2 -G0 -mips3 -mgp32 -mfp32
evidence: controlled
date: 2026-12-02
---

The benchmark replays 12 frozen N64 MIPS candidates with real compiler output and the normal linked-byte judge in
fresh scratch projects. The cases are synthetic and weighted toward single-operand edits, with load width, store
order and a wide miss as controls. Each policy ran seven times on an Apple M5 Max, one run at a time. Candidate
revision hashes and first judged scores agreed across all runs. The old implementation was commit `2b0886ffd`.

| Workflow | Exact on first response | Exact by end | Tool calls | Recorded compile attempts | Compiler invocations | Median total tool time |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Old default, submission only | 0 | 0 | 12 | 12 | 25 | 0.432 s |
| New default, submission only | 6 | 6 | 12 | 29 | 53 | 1.694 s |
| Old default with explicit follow-up | 0 | 6 | 24 | 32 | 73 | 2.111 s |
| New default with explicit follow-up | 6 | 6 | 18 | 35 | 75 | 2.865 s |

The follow-up policy calls `try_local_repairs(max_trials=3)` once for each function that remains open after
the submission. The same six functions closed under both follow-up policies. Their median combined tool time
was 0.908 s before and 0.886 s after. Each needed one tool call instead of two. The six exact repairs changed
small literals in arithmetic, comparison, masking and stores. Large-immediate, shift, width, loop, store order
and wide-miss cases remained open. On this corpus, following up on every remaining miss cost more total local
time with the new policy even though it saved six last-mile tool turns. No model calls or provider latency are
included. The exact rates and timings describe this corpus and compiler.

To reproduce, run the updated checkout's `tools/benchmark_agent_repairs.py` with the Python environment and
`PYTHONPATH=src` of each checkout in turn. Run with `--repeats 7` and again with `--repeats 7 --follow-up`.
The benchmark emits the source revision, original score, match result and timing for every replay. It uses the
installed pinned compiler and builds its own synthetic targets outside the timed interval.
