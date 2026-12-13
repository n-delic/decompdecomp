---
title: Extending a face-depth carrier displaced the camera and matrix registers
kind: experiment
compiler: SN GCC 2.7.2 (sn-n64-272-0001) -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-13
---

A large Nintendo 64 renderer uses separate phases for reading the mesh header, clipping faces, and projecting visible vertices. A scratch candidate used one union to carry the header pointer and then the depth bound. Two switch arms already used the union for depth. Extending the same storage to the raw and normalized bounds in every relevant arm raised the linked scratch score from 69,927 to 72,037.

The original compiler's local and global register-allocation dumps show that saved camera pointers occupy `s0` over the scale call. The extended depth bound receives `s1`, and the projected face pointer and matrix move to `s2` and `s3`. The linked target uses `s0` for the quad depth bound, `s1` for the face pointer, `s2` for the matrix, and `s5` for the camera at those sites.

Moving the camera declaration from each projection block to function scope raised the scratch score to 75,277. The camera moved into the global allocation pass, where it still received `s0`. Reusing a real camera capture at one selected site in each face restored `s0` for the depth bound, but the camera then occupied `s1`. The projected face pointer and matrix remained displaced, and the scratch score was 74,262.

These are comparisons with one ROM and one compiler profile. The linked scratch judge handles indexed ROM literals consistently across the trials. The compiler dumps identify actual assignments in these builds. They give a reason to check both allocator passes before generalizing a storage reuse that helps in selected branches.
