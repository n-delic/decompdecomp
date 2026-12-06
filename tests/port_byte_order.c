/* A small game-shaped program for tests/test_port_byte_order.py: writes at one size, reads at another, as N64 code does. */
#include <stdint.h>
#include <string.h>
#include <stdio.h>
#include "byte_order.h"

static uint32_t word;
static uint16_t pair[2];
static uint8_t bytes[4];
static uint32_t copy_dst, copy_src;
static uint32_t rom[2];
static uint32_t unwritten;

int main(int argc, char **argv) {
    (void)argc;
    /* 1: a 4-byte value read back one byte at a time is fine at size 1, but two 2-byte fields read as one 4-byte value is not */
    BO_STORE(pair[0], 0x1122); BO_STORE(pair[1], 0x3344);
    bo_frame(); bo_frame();
    uint32_t joined = BO_LOAD(*(uint32_t *)pair);                       /* line A: finding, frame 2 */
    (void)joined;
    /* 2: same-size round trip is not a finding */
    BO_STORE(word, 0xAABBCCDD);
    uint32_t same = BO_LOAD(word);
    (void)same;
    /* 3: a 4-byte int written, read as its first byte through a pointer: finding at size 1? no: one byte has no order */
    uint8_t first = BO_LOAD(((uint8_t *)&word)[0]);
    (void)first;
    /* 4: bytes written one at a time, read as a 4-byte value */
    for (int i = 0; i < 4; i++) BO_STORE(bytes[i], (uint8_t)(i + 1));
    uint32_t assembled = BO_LOAD(*(uint32_t *)bytes);                   /* line B: finding */
    (void)assembled;
    /* 5: a same-size copy-through (memcpy of a word, recorded as a word) is not a finding */
    copy_src = 0x01020304; bo_store(&copy_src, 4, "sample.c", 1);
    memcpy(&copy_dst, &copy_src, 4); bo_store(&copy_dst, 4, "sample.c", 2);
    uint32_t again = BO_LOAD(copy_dst);
    (void)again;
    /* 6: ROM words converted to the host's order count as written at 4 bytes; reading them as 4 is fine */
    rom[0] = 0x0A0B0C0D; rom[1] = 0x0E0F1011; bo_store_n(rom, 4, 2, NULL, 0);
    uint32_t r = BO_LOAD(rom[1]);
    (void)r;
    /* 7: bytes nothing wrote match anything */
    uint32_t nothing = BO_LOAD(unwritten);
    (void)nothing;
    /* 8: the same bad line twice counts twice */
    for (int i = 0; i < 2; i++) { uint32_t again2 = BO_LOAD(*(uint32_t *)bytes); (void)again2; }  /* line C */
    if (argv[1]) return bo_report(argv[1]) ? 1 : 0;
    return 0;
}
