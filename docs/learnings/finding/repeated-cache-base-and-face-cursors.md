---
title: Share the projection-cache base and recover one face cursor
kind: finding
compiler: sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
families: shared_projection_cache_base, collapse_parallel_face_cursors
date: 2026-12-11
---

An N64 renderer tests a byte in a projection validity table and publishes
the validity byte after a miss. The target repeatedly materializes the
table address. Binding one local pointer to the table at function entry
and keeping the index reads and writes based on it moved the linked-byte
score from 339,494 to 323,935. Binding the pointer separately at each
lookup scored 337,642. Rewriting only reads or only stores left the score
at 339,494. The Rust repair generated the measured 323,935 candidate.

The draft walked each face with a byte cursor and a second cursor at a
fixed positive offset. It advanced both by the same stride. Rebuilding
the halfword accesses as offsets from the first cursor let the compiler
derive its own cursor. The grouped Rust repair improved from 323,935 to
288,191. A hand rewrite covering nine loops scored 290,644. Collapsing
only the projected quad cursors regressed above 560,000, so the repair
offers the group together. The narrower source form lost with the
alternate compiler passes disabled, even though those flags had helped
the earlier draft.
