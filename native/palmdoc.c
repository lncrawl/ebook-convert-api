/* PalmDOC compression for MOBI, AZW3 and PDB output, in place of the one in Calibre.
 *
 * Calibre looks for earlier text by comparing at every byte before it, up to eight times over,
 * which is most of the time a long book takes. Here the places where the same three bytes stood
 * are kept in lists, so only those are compared. The output is the same, byte for byte.
 *
 * A match is the longest of 3 to 10 bytes that ends before the current byte and starts at most
 * 2047 bytes back, and of those the nearest.
 */

#include <stdint.h>
#include <stdlib.h>
#include <string.h>

#define MIN_MATCH 3
#define MAX_MATCH 10
#define MAX_DISTANCE 2047
#define BUCKETS 4096

static unsigned bucket(const uint8_t *p) {
    return ((p[0] | (uint32_t)p[1] << 8 | (uint32_t)p[2] << 16) * 2654435761u) >> 20;
}

static int is_plain(uint8_t c) { return c == 0 || (c > 8 && c < 0x80); }

/* `out` needs room for twice `size`. Returns the bytes written, or -1 without memory. */
long palmdoc_compress(const uint8_t *in, long size, uint8_t *out) {
    int32_t head[BUCKETS];
    int32_t *previous = malloc(sizeof(int32_t) * (size > 0 ? size : 1));
    uint8_t *start = out;
    long i = 0, listed = 0;

    if (previous == NULL) return -1;
    memset(head, -1, sizeof head);

    while (i < size) {
        if (i > 10 && size - i > 10) {
            long best = 0, distance = 0;
            for (; listed < i; listed++) {
                unsigned b = bucket(in + listed);
                previous[listed] = head[b];
                head[b] = (int32_t)listed;
            }
            for (long j = head[bucket(in + i)]; j >= 0 && i - j <= MAX_DISTANCE; j = previous[j]) {
                long most = i - j < MAX_MATCH ? i - j : MAX_MATCH, n = 0;
                while (n < most && in[j + n] == in[i + n]) n++;
                if (n > best) {
                    best = n;
                    distance = i - j;
                    if (n == MAX_MATCH) break;
                }
            }
            if (best >= MIN_MATCH) {
                unsigned code = 0x8000 + (unsigned)(distance << 3) + (unsigned)(best - MIN_MATCH);
                *out++ = (uint8_t)(code >> 8);
                *out++ = (uint8_t)code;
                i += best;
                continue;
            }
        }

        uint8_t c = in[i++];
        if (c == ' ' && i < size && in[i] >= 0x40 && in[i] <= 0x7F) {
            *out++ = in[i++] ^ 0x80; /* a space and a letter in one byte */
        } else if (is_plain(c)) {
            *out++ = c;
        } else { /* up to 8 bytes as they are, after their number */
            uint8_t *count = out++;
            *out++ = c;
            *count = 1;
            while (i < size && *count < 8 && !is_plain(in[i])) {
                *out++ = in[i++];
                ++*count;
            }
        }
    }
    free(previous);
    return out - start;
}
