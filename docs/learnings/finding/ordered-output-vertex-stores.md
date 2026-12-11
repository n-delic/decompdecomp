---
title: Typed vertex cursor and source field order
kind: finding
compiler: sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
families: vertex_store_cursor_order
date: 2026-12-11
---

An N64 renderer makes three- and four-vertex packets. The draft copied
the destination pointer to a byte cursor and wrote halfwords to offsets
that ran across several records. It wrote the fields in the order the
scheduler emitted them, with the Z store often appearing after the
texture and color stores.

A matched neighboring renderer wrote each 16-byte vertex through a typed
pointer and advanced it after X, Y, Z, S, T, RG and BA. Restoring that
source order and writing through the advancing pointer changed the exact
judge's score from 438,981 to 395,860. The registry generated the same
measured improvement. Reconstructing the pointer with the draft field
order scored 450,370. Capturing the source vertex pointer per vertex,
or staging its coordinates explicitly, also regressed on a later seed.

These measurements are from one full renderer. The Rust regression
uses a synthetic triangle and checks the field order and cursor steps.
The repair declines a store run that calls a function or skips a record.
