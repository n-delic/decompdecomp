/*
 * Byte-order recorder for an N64 port (decompdecomp, docs/PORTING.md phase 4; port/byte_order.py reads its report).
 *
 * The console is big-endian and a PC is little-endian. Game code that writes a value at one size and reads the same
 * bytes at another (one byte of a 4-byte int, two 2-byte fields read as one 4-byte value) reads a different value on
 * a PC. An instrumented build calls these hooks next to the game's stores and loads (see BO_STORE / BO_LOAD); the
 * recorder remembers, for every byte written, what the console's memory would hold, and on a load compares what the
 * console would have read with what the PC read.
 *
 * - bo_store(addr, size, file, line): call AFTER the store. The console's bytes are the stored value's bytes in
 *   big-endian order; the PC holds them little-endian, so byte i of the console is the PC's byte size-1-i.
 * - bo_store_n(...): the same for `count` consecutive values of `size`, such as ROM data converted to host order
 *   (file NULL: "<rom>"). Converted bytes count as written at their converted size.
 * - bo_load(addr, size, file, line): call BEFORE the load. Where the bytes known to the recorder disagree with what the
 *   PC will read, the line is a finding. A same-size copy-through never disagrees; bytes nothing wrote match anything.
 * - bo_forget(addr, length): memory something outside the instrumented code wrote (DMA, memcpy, the host): what the
 *   recorder knew of it is dropped, since the bytes it remembers are no longer there.
 * - bo_frame(): the port calls it once per frame, so a finding names the frame it first showed in.
 * - bo_report(path): writes the report (called at exit when DECOMP_BYTE_ORDER_REPORT names a file).
 *
 * Plain C11 and POSIX threads. The hooks take one lock: the instrumented build is for finding spots, not for play.
 */
#ifndef DECOMP_BYTE_ORDER_H
#define DECOMP_BYTE_ORDER_H

#include <stddef.h>

#ifdef __cplusplus
extern "C" {
#endif

void bo_store(const void *addr, unsigned size, const char *file, int line);
void bo_store_n(const void *addr, unsigned size, size_t count, const char *file, int line);
void bo_load(const void *addr, unsigned size, const char *file, int line);
void bo_forget(const void *addr, size_t length);
void bo_frame(void);
int bo_report(const char *path);
void bo_reset(void);

#ifdef __cplusplus
}
#endif

/* What a source rewrite wraps around game accesses: `BO_STORE(p, v)` stores then records, `BO_LOAD(p)` records then loads. */
#define BO_STORE(lvalue, value) ((void)((lvalue) = (value)), bo_store(&(lvalue), sizeof(lvalue), __FILE__, __LINE__))
#define BO_LOAD(lvalue) (bo_load(&(lvalue), sizeof(lvalue), __FILE__, __LINE__), (lvalue))

#endif
