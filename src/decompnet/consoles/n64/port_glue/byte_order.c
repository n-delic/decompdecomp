/* Byte-order recorder (byte_order.h). Shadow memory in 4 KiB pages found by a hash; sites interned by file and line. */

#include "byte_order.h"

#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define PAGE_BITS 12
#define PAGE_SIZE (1u << PAGE_BITS)
#define WRITERS 8

typedef struct { uint32_t site; uint8_t size, byte, known; } Cell;  /* byte: what the console's memory holds here */
typedef struct Page { uintptr_t base; Cell cells[PAGE_SIZE]; } Page;
typedef struct { const char *file; int line; } Site;
typedef struct { uint32_t writer; uint8_t size; } Writer;
typedef struct { uint32_t site, size; uint64_t count, first_frame; int writers; Writer by[WRITERS]; } Finding;

static pthread_mutex_t lock = PTHREAD_MUTEX_INITIALIZER;
static Page **pages; static size_t page_cap, page_count;
static Site *sites; static size_t site_count, site_cap;
static Finding *found; static size_t found_count, found_cap;
static uint64_t frame;
static int exit_hook;

static void at_exit_report(void);

static Page *page_of(uintptr_t addr, int create) {
    uintptr_t base = addr >> PAGE_BITS;
    if (page_count * 2 >= page_cap) {
        size_t cap = page_cap ? page_cap * 2 : 1024;
        Page **grown = calloc(cap, sizeof *grown);
        for (size_t i = 0; i < page_cap; i++)
            if (pages[i])
                for (size_t h = (pages[i]->base * 0x9E3779B97F4A7C15ull) % cap;; h = (h + 1) % cap)
                    if (!grown[h]) { grown[h] = pages[i]; break; }
        free(pages); pages = grown; page_cap = cap;
    }
    for (size_t h = (base * 0x9E3779B97F4A7C15ull) % page_cap;; h = (h + 1) % page_cap) {
        if (!pages[h]) {
            if (!create) return NULL;
            pages[h] = calloc(1, sizeof(Page)); pages[h]->base = base; page_count++;
            return pages[h];
        }
        if (pages[h]->base == base) return pages[h];
    }
}

static Cell *cell_of(uintptr_t addr, int create) {
    Page *page = page_of(addr, create);
    return page ? &page->cells[addr & (PAGE_SIZE - 1)] : NULL;
}

static uint32_t site_of(const char *file, int line) {
    if (!file) file = "<rom>";
    for (size_t i = 0; i < site_count; i++)  /* few lines in a game read or write, and they repeat: newest first would not help */
        if (sites[i].line == line && (sites[i].file == file || !strcmp(sites[i].file, file))) return (uint32_t)i;
    if (site_count == site_cap) { site_cap = site_cap ? site_cap * 2 : 256; sites = realloc(sites, site_cap * sizeof *sites); }
    sites[site_count] = (Site){file, line};
    return (uint32_t)site_count++;
}

static void arm(void) {
    if (!exit_hook) {
        exit_hook = 1;
        if (getenv("DECOMP_BYTE_ORDER_REPORT")) atexit(at_exit_report);
    }
}

static void store_locked(const uint8_t *at, unsigned size, uint32_t site) {
    if (size == 0 || size > 8) return;
    for (unsigned i = 0; i < size; i++) {
        Cell *c = cell_of((uintptr_t)at + i, 1);
        c->site = site; c->size = (uint8_t)size; c->known = 1; c->byte = at[size - 1 - i];
    }
}

void bo_store(const void *addr, unsigned size, const char *file, int line) {
    pthread_mutex_lock(&lock); arm();
    store_locked(addr, size, site_of(file, line));
    pthread_mutex_unlock(&lock);
}

void bo_store_n(const void *addr, unsigned size, size_t count, const char *file, int line) {
    pthread_mutex_lock(&lock); arm();
    uint32_t site = site_of(file, line);
    for (size_t k = 0; k < count; k++) store_locked((const uint8_t *)addr + k * size, size, site);
    pthread_mutex_unlock(&lock);
}

void bo_load(const void *addr, unsigned size, const char *file, int line) {
    if (size < 2 || size > 8) return;  /* one byte has no order */
    const uint8_t *at = addr;
    pthread_mutex_lock(&lock); arm();
    int differs = 0;
    for (unsigned i = 0; i < size && !differs; i++) {
        Cell *c = cell_of((uintptr_t)at + i, 0);
        /* the console's byte i is the most significant first; the PC's value has its byte size-1-i there */
        if (c && c->known && c->byte != at[size - 1 - i]) differs = 1;
    }
    if (differs) {
        uint32_t site = site_of(file, line);
        Finding *f = NULL;
        for (size_t i = 0; i < found_count; i++) if (found[i].site == site && found[i].size == size) { f = &found[i]; break; }
        if (!f) {
            if (found_count == found_cap) { found_cap = found_cap ? found_cap * 2 : 64; found = realloc(found, found_cap * sizeof *found); }
            f = &found[found_count++];
            memset(f, 0, sizeof *f); f->site = site; f->size = size; f->first_frame = frame;
        }
        f->count++;
        for (unsigned i = 0; i < size; i++) {
            Cell *c = cell_of((uintptr_t)at + i, 0);
            if (!c || !c->known || c->size == size) continue;  /* a same-size writer is not what disagrees */
            int seen = 0;
            for (int w = 0; w < f->writers; w++) if (f->by[w].writer == c->site && f->by[w].size == c->size) seen = 1;
            if (!seen && f->writers < WRITERS) f->by[f->writers++] = (Writer){c->site, c->size};
        }
    }
    pthread_mutex_unlock(&lock);
}

void bo_forget(const void *addr, size_t length) {
    pthread_mutex_lock(&lock);
    for (size_t i = 0; i < length; i++) {
        Cell *c = cell_of((uintptr_t)addr + i, 0);
        if (c) c->known = 0;
    }
    pthread_mutex_unlock(&lock);
}

void bo_frame(void) { pthread_mutex_lock(&lock); frame++; pthread_mutex_unlock(&lock); }

int bo_report(const char *path) {
    FILE *out = fopen(path, "w");
    if (!out) return -1;
    pthread_mutex_lock(&lock);
    fprintf(out, "# decompdecomp byte-order report 1\n# read\tsize\tcount\tfirst_frame\twriters (file:line/size)\n");
    for (size_t i = 0; i < found_count; i++) {
        Finding *f = &found[i];
        fprintf(out, "%s:%d\t%u\t%llu\t%llu\t", sites[f->site].file, sites[f->site].line, f->size,
                (unsigned long long)f->count, (unsigned long long)f->first_frame);
        for (int w = 0; w < f->writers; w++)
            fprintf(out, "%s%s:%d/%u", w ? "," : "", sites[f->by[w].writer].file, sites[f->by[w].writer].line, f->by[w].size);
        fputc('\n', out);
    }
    pthread_mutex_unlock(&lock);
    return fclose(out);
}

void bo_reset(void) {
    pthread_mutex_lock(&lock);
    for (size_t i = 0; i < page_cap; i++) free(pages[i]);
    free(pages); pages = NULL; page_cap = page_count = 0;
    found_count = 0; frame = 0;
    pthread_mutex_unlock(&lock);
}

static void at_exit_report(void) {
    const char *path = getenv("DECOMP_BYTE_ORDER_REPORT");
    if (path) bo_report(path);
}
