// SPDX-License-Identifier: GPL-3.0-or-later
// Link to libasound for the real element representation. No sound device.
#include <assert.h>
#include <string.h>
#include <alsa/asoundlib.h>
static int put(snd_ctl_t *, snd_ctl_elem_value_t *);
static int get(snd_ctl_t *, snd_ctl_elem_value_t *);
#define snd_ctl_elem_write put
#define snd_ctl_elem_read get
#include "a52-speaker.h"

static int values[10], writes, fail_at, reads, read_error, insert_after;
static int field(snd_ctl_elem_value_t *v)
{
    for (int i = 0; i < 10; ++i) {
        if (!strcmp(a52_names[i], snd_ctl_elem_value_get_name(v))) {
            assert(snd_ctl_elem_value_get_interface(v) ==
                   (i == JACK ? SND_CTL_ELEM_IFACE_CARD : SND_CTL_ELEM_IFACE_MIXER));
            return i;
        }
    }
    abort();
}

static int put(snd_ctl_t *ctl, snd_ctl_elem_value_t *v)
{
    int i = field(v);
    assert(i >= RIGHT);
    if (++writes == fail_at)
        return -1;
    values[i] = i >= LEFT_CH ? (int)snd_ctl_elem_value_get_enumerated(v, 0) :
                              (int)snd_ctl_elem_value_get_integer(v, 0);
    if (writes == insert_after)
        values[JACK] = 1;
    return 0;
}

static int get(snd_ctl_t *ctl, snd_ctl_elem_value_t *v)
{
    int i = field(v);
    if (++reads == read_error)
        return -1;
    if (i >= LEFT_CH)
        snd_ctl_elem_value_set_enumerated(v, 0, values[i]);
    else
        snd_ctl_elem_value_set_integer(v, 0, values[i]);
    return 0;
}

static void reset(void)
{
    const int initial[] = {1, 0, 1, 0, 0, 94, 0, 8, 3, 2};
    memcpy(values, initial, sizeof(values));
    writes = fail_at = reads = read_error = insert_after = 0;
}

int main(void)
{
    int nreads, nwrites;
    (void)a52_speaker;
    reset();
    assert(a52_route(NULL, true));
    assert(values[LEFT] == 98 && values[RIGHT] == 110 && values[LEFT_CH] == 1 &&
           values[RIGHT_CH] == 2 && values[LEFT_GAIN] == 0 && values[RIGHT_GAIN] == 8);
    nreads = reads;
    nwrites = writes;
    assert(a52_route(NULL, false));
    assert(values[LEFT] == 94 && values[RIGHT] == 0 && values[LEFT_CH] == 3);
    for (int i = 1; i <= 4; ++i) {
        reset();
        assert(a52_route(NULL, true));
        fail_at = writes + i;
        assert(!a52_route(NULL, false));
        assert(values[LEFT] == 94 && values[RIGHT] == 0 && values[LEFT_CH] == 3);
    }
    for (int i = QUIN; i <= JACK; ++i) {
        reset();
        values[i] ^= 1;
        assert(!a52_route(NULL, true) && !writes);
    }
    for (int i = 1; i <= nwrites; ++i) {
        reset();
        fail_at = i;
        assert(!a52_route(NULL, true) && values[RIGHT] == 0 && values[LEFT] == 94);
        reset();
        insert_after = i;
        assert(!a52_route(NULL, true) && values[RIGHT] == 0);
    }
    for (int i = 1; i <= nreads; ++i) {
        reset();
        read_error = i;
        assert(!a52_route(NULL, true) && values[RIGHT] == 0);
    }
    reset();
    assert(!a52_amplifiers_active(NULL) && !writes);
    assert(a52_route(NULL, true));
    writes = 0;
    assert(a52_amplifiers_active(NULL) && !writes);
    for (int i = QUIN; i <= RIGHT_CH; ++i) {
        values[i] ^= 1;
        assert(!a52_amplifiers_active(NULL) && !writes);
        values[i] ^= 1;
    }
    for (int i = 1; i <= 14; ++i) {
        reads = 0;
        read_error = i;
        assert(!a52_amplifiers_active(NULL) && !writes);
    }
    puts("PASS speaker readback, mismatches and read failures without writes");
    printf("receiver and speaker, four disable failures, four guard refusals, %d read failures, "
           "%d write failures and %d jack transitions passed\n", nreads, nwrites, nwrites);
}
