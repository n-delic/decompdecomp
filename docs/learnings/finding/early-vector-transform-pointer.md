---
title: Bind the output-vector pointer before a fixed-point transform
kind: finding
compiler: sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
families: early_vector_transform_pointer
date: 2026-12-11
---

An N64 renderer applies a fixed-point matrix to three signed halfwords,
widens the result to a three-word vector, scales it, then calls a
normalization routine that reads and writes it. The target prepares
the vector address while computing the matrix product.

Binding the output pointer before the three axis calculations and
using it for the widened stores and the normalization arguments moved
the linked-byte score from 395,860 to 379,734. The Rust registry's
generated candidate reproduced the improvement. Its synthetic tests
cover the pointer binding and a block where an extra use of the whole
vector prevents the rewrite.
