/* TCR compression, in place of the one in Calibre, which copies the whole text for every byte of
 * it and so takes hours for a long book.
 *
 * A TCR file is "!!8-Bit!!", then what each of the 256 byte values stands for (a length and that
 * many bytes), then the text in those values. Here a value the text does not use is given to the
 * pair of values that stands next to each other most often, over and over until none is left.
 */

#include <stdint.h>
#include <stdlib.h>
#include <string.h>

#define VALUES 256
#define MAX_ENTRY 255
#define MIN_COUNT 4   /* a pair seen less often saves nothing, as its entry takes room too */
#define MAX_ROUNDS 1024

static const char MAGIC[] = "!!8-Bit!!";

/* `out` needs room for `size` and 66000 bytes more. Returns the bytes written, or -1 without
 * memory. */
long tcr_compress(const uint8_t *in, long size, uint8_t *out) {
    static const long HEADER = sizeof MAGIC - 1;
    uint8_t (*entry)[MAX_ENTRY] = calloc(VALUES, sizeof *entry);
    uint32_t *pairs = malloc(sizeof(uint32_t) * VALUES * VALUES);
    uint8_t *text = malloc(size > 0 ? size : 1);
    int length[VALUES] = {0};
    long at = -1;

    if (entry == NULL || pairs == NULL || text == NULL) goto done;
    memcpy(text, in, size);
    for (int v = 0; v < VALUES; v++) entry[v][0] = (uint8_t)v;
    for (long i = 0; i < size; i++) length[text[i]] = 1;

    for (int round = 0; round < MAX_ROUNDS; round++) {
        int used[VALUES] = {0}, unused = -1;
        uint32_t most = 0;
        int first = 0, second = 0;

        memset(pairs, 0, sizeof(uint32_t) * VALUES * VALUES);
        for (long i = 0; i < size; i++) used[text[i]] = 1;
        for (int v = VALUES - 1; v >= 0; v--) {
            if (!used[v]) {
                length[v] = 0;
                unused = v;
            }
        }
        if (unused < 0) break;
        for (long i = 0; i + 1 < size; i++) {
            pairs[text[i] << 8 | text[i + 1]]++;
            /* of three equal ones only the first two can be replaced */
            if (i + 2 < size && text[i] == text[i + 1] && text[i + 1] == text[i + 2]) i++;
        }
        for (int a = 0; a < VALUES; a++)
            for (int b = 0; b < VALUES; b++)
                if (pairs[a << 8 | b] > most && length[a] + length[b] <= MAX_ENTRY) {
                    most = pairs[a << 8 | b];
                    first = a;
                    second = b;
                }
        if (most < MIN_COUNT || most <= (uint32_t)(length[first] + length[second])) break;

        memcpy(entry[unused], entry[first], length[first]);
        memcpy(entry[unused] + length[first], entry[second], length[second]);
        length[unused] = length[first] + length[second];
        long to = 0;
        for (long i = 0; i < size; to++) {
            if (i + 1 < size && text[i] == first && text[i + 1] == second) {
                text[to] = (uint8_t)unused;
                i += 2;
            } else {
                text[to] = text[i++];
            }
        }
        size = to;
    }

    memcpy(out, MAGIC, HEADER);
    at = HEADER;
    for (int v = 0; v < VALUES; v++) {
        out[at++] = (uint8_t)length[v];
        memcpy(out + at, entry[v], length[v]);
        at += length[v];
    }
    memcpy(out + at, text, size);
    at += size;
done:
    free(entry);
    free(pairs);
    free(text);
    return at;
}
