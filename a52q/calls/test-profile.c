// SPDX-License-Identifier: GPL-3.0-or-later
// Historical b82bad16 fixture. Apply speaker.patch and restore-profile.patch only.
// With transitions.patch the callback takes different data. Use test-transitions.sh.
// Compile with function sections and garbage-collect the unused daemon code.
#include <assert.h>
#include "cad-pulse.c"

static const char *selected;

pa_operation *
pa_context_set_card_profile_by_index(pa_context *ctx, uint32_t index, const char *name,
                                     pa_context_success_cb_t cb, void *data)
{
    selected = name;
    return NULL;  // completion frees the operation
}

void pa_operation_unref(pa_operation *op)
{
    abort();
}

static void select_mode(CadPulse *pulse, pa_card_info *card, guint value)
{
    CadPulseOperation *op = g_new0(CadPulseOperation, 1);
    op->pulse = pulse;
    op->value = value;
    selected = NULL;
    set_card_profile(NULL, card, 0, op);
}

int main(void)
{
    pa_card_profile_info2 one = {.name="HiFi (Mic1)", .available=1, .priority=8700};
    pa_card_profile_info2 two = {.name="HiFi (Mic2)", .available=1, .priority=8600};
    pa_card_profile_info2 call = {.name="Voice Call (Mic1)", .available=1, .priority=4700};
    pa_card_profile_info2 headset = {.name="HiFi (Headset)", .available=0, .priority=9800};
    pa_card_profile_info2 *list[] = {&one, &two, &call, &headset, NULL};
    pa_card_info card = {.index=3, .n_profiles=4, .profiles2=list, .active_profile2=&two};
    CadPulse state = {.card_id=3};

    select_mode(&state, &card, 1);
    assert(selected == call.name);
    card.active_profile2 = &call;
    select_mode(&state, &card, 1);
    assert(!selected);
    select_mode(&state, &card, 0);
    assert(selected == two.name);
    two.available = 0;
    select_mode(&state, &card, 0);
    assert(selected == one.name);
    headset.available = 1;
    select_mode(&state, &card, 0);
    assert(selected == headset.name);
    g_clear_pointer(&state.saved_hifi, g_free);
    select_mode(&state, &card, 0);
    assert(selected == headset.name);
    card.active_profile2 = &headset;
    select_mode(&state, &card, 0);
    assert(!selected);
    puts("PASS restoration, duplicate selection, unplug, headset and absent history");
    return 0;
}
