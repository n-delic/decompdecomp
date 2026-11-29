/* Exact call-context cache: eviction repeats a capture and never drops work. */
#ifndef DECOMP_CALL_CACHE_H
#define DECOMP_CALL_CACHE_H
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

/* This is only an I/O cache. Evicting it repeats captures, never drops work. */
#define CALL_CACHE_LIMIT (32u << 20)
struct call_watch { uint32_t offset, length; unsigned char *bytes; };
struct call_cache { uint32_t pc, target, count; struct call_watch *watch; };
static struct call_cache *call_cache;
static size_t call_cache_count, call_cache_bytes;

static void clear_call_cache(void) {
    for (size_t i = 0; i < call_cache_count; i++) {
        for (uint32_t j = 0; j < call_cache[i].count; j++) free(call_cache[i].watch[j].bytes);
        free(call_cache[i].watch);
    }
    free(call_cache);
    call_cache = NULL;
    call_cache_count = call_cache_bytes = 0;
}

static int cached_call(uint32_t pc, uint32_t target, const unsigned char *ram) {
    for (size_t i = 0; i < call_cache_count; i++) {
        struct call_cache *entry = &call_cache[i];
        if (entry->pc != pc || entry->target != target) continue;
        for (uint32_t j = 0; j < entry->count; j++) {
            struct call_watch *w = &entry->watch[j];
            if (memcmp(ram+w->offset, w->bytes, w->length)) return 0;
        }
        return 1;
    }
    return 0;
}

static void remember_call(uint32_t pc, uint32_t target, const unsigned char *ram, uint32_t size,
                          const uint32_t *ranges, uint32_t count) {
    size_t bytes = sizeof(struct call_cache) + (size_t)count * sizeof(struct call_watch);
    if (!count || bytes > CALL_CACHE_LIMIT) return;
    for (uint32_t i = 0; i < count; i++) {
        uint32_t at = ranges[2*i], len = ranges[2*i+1];
        if (!len || at > size || len > size-at || at % 4 || len % 4) return;
        bytes += len;
        if (bytes > CALL_CACHE_LIMIT) return;
    }
    /* Replace an older version of this context by evicting the cache. This is
       intentionally conservative: an eviction costs time, not evidence. */
    for (size_t i = 0; i < call_cache_count; i++)
        if (call_cache[i].pc == pc && call_cache[i].target == target) { clear_call_cache(); break; }
    if (call_cache_bytes + bytes > CALL_CACHE_LIMIT) clear_call_cache();
    struct call_watch *watch = calloc(count, sizeof *watch);
    if (!watch) return;
    for (uint32_t i = 0; i < count; i++) {
        watch[i].offset = ranges[2*i]; watch[i].length = ranges[2*i+1];
        watch[i].bytes = malloc(watch[i].length);
        if (!watch[i].bytes) {
            for (uint32_t j = 0; j < i; j++) free(watch[j].bytes);
            free(watch);
            return;
        }
        memcpy(watch[i].bytes, ram+watch[i].offset, watch[i].length);
    }
    struct call_cache *next = realloc(call_cache, (call_cache_count+1)*sizeof *call_cache);
    if (!next) {
        for (uint32_t i = 0; i < count; i++) free(watch[i].bytes);
        free(watch);
        return;
    }
    call_cache = next;
    call_cache[call_cache_count++] = (struct call_cache){pc, target, count, watch};
    call_cache_bytes += bytes;
}

#endif
