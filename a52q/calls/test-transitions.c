// SPDX-License-Identifier: GPL-3.0-or-later
// test-transitions.sh substitutes the singleton and physical cleanup functions.
// Exercise the actual SelectMode entry point, asynchronous lookup and completion.
#include <assert.h>
#include "fixture-pulse.c"

static pa_card_profile_info2 one = {.name="HiFi (Mic1)", .available=1, .priority=8700};
static pa_card_profile_info2 two = {.name="HiFi (Mic2)", .available=1, .priority=8600};
static pa_card_profile_info2 call = {.name="Voice Call (Mic1)", .available=1, .priority=4700};
static pa_card_profile_info2 headset = {.name="HiFi (Headset)", .available=0, .priority=9800};
static pa_card_profile_info2 *list[] = {&one, &two, &call, &headset, NULL};
static pa_card_info card = {.index=3, .n_profiles=4, .profiles2=list, .active_profile2=&two};
static CadPulse state = {.card_id=3, .has_voice_profile=TRUE, .audio_mode=CALL_AUDIO_MODE_DEFAULT};
static int queries, writes, unmute, disable, replies, refused, cancel_count, refs;
static gboolean reject_get, reject_set;
static pa_card_info_cb_t query_cb[32];
static void *query_data[32];
static pa_context_success_cb_t write_cb[32];
static void *write_data[32];
static char targets[32][64], results[64];

CadPulse *cad_pulse_get_default(void) { return &state; }
void g_object_set(gpointer obj, const gchar *key, ...) {}
void cad_pulse_mute_mic(gboolean mute, CadOperation *op)
{
    assert(!mute);
    unmute++;
    g_free(op);
}
void cad_pulse_enable_speaker(gboolean enable, CadOperation *op)
{
    assert(!enable);
    disable++;
    g_free(op);
}

pa_operation *pa_context_get_card_info_by_index(pa_context *ctx, uint32_t index,
                                               pa_card_info_cb_t cb, void *data)
{
    if (reject_get)
        return NULL;
    assert(index == card.index && queries < 32);
    query_cb[queries] = cb;
    query_data[queries] = data;
    refs++;
    return (pa_operation *)&query_data[queries++];
}

pa_operation *pa_context_set_card_profile_by_index(pa_context *ctx, uint32_t index,
                                                  const char *name,
                                                  pa_context_success_cb_t cb, void *data)
{
    if (reject_set)
        return NULL;
    assert(index == card.index && writes < 32);
    g_strlcpy(targets[writes], name, sizeof targets[0]);
    write_cb[writes] = cb;
    write_data[writes] = data;
    refs++;
    return (pa_operation *)&write_data[writes++];
}

void pa_operation_cancel(pa_operation *op) { assert(op); cancel_count++; }
void pa_operation_unref(pa_operation *op) { assert(op && refs > 0); refs--; }

static void reply(CadOperation *op)
{
    assert(replies < sizeof results - 1);
    results[replies++] = op->success ? '0' + GPOINTER_TO_UINT(op->value) : 'x';
    refused += !op->success;
}

static void request(guint mode)
{
    CadOperation *op = g_new0(CadOperation, 1);
    op->type = CAD_OPERATION_SELECT_MODE;
    op->callback = reply;
    op->value = GUINT_TO_POINTER(mode);
    cad_pulse_select_mode(mode, op);
}

static void deliver(int i, pa_card_info *info, int eol)
{
    assert(i < queries);
    if (info)
        query_cb[i](state.ctx, info, 0, query_data[i]);
    query_cb[i](state.ctx, NULL, eol, query_data[i]);
}

pa_operation *pa_context_set_sink_port_by_index(pa_context *ctx, uint32_t i, const char *name,
                                               pa_context_success_cb_t cb, void *data) { abort(); }
pa_operation *pa_context_get_sink_info_by_index(pa_context *ctx, uint32_t i,
                                               pa_sink_info_cb_t cb, void *data) { abort(); }

#ifndef BASELINE
static void complete(int i, pa_card_profile_info2 *target, int success)
{
    if (i >= writes || strcmp(targets[i], target->name))
        fprintf(stderr, "write %d of %d: expected %s, got %s\n", i, writes,
                target->name, i < writes ? targets[i] : "none");
    assert(i < writes && !strcmp(targets[i], target->name));
    if (success)
        card.active_profile2 = target;
    write_cb[i](state.ctx, success, write_data[i]);
}

#endif

#ifdef EXTERNAL
static int mic_writes, mic_replies;
static gboolean allow_mic, mic_success;
static pa_context_success_cb_t mic_cb;
static void *mic_data;

pa_operation *pa_context_set_source_mute_by_index(pa_context *ctx, uint32_t index, int mute,
                                                   pa_context_success_cb_t cb, void *data)
{
    assert(ctx == state.ctx && index == state.source_id && mute && !mic_cb);
    mic_writes++;
    if (!allow_mic)
        return NULL;
    mic_cb = cb;
    mic_data = data;
    refs++;
    return (pa_operation *)&mic_data;
}

static void mic_reply(CadOperation *op)
{
    mic_replies++;
    mic_success = op->success;
}

static void mute_request(void)
{
    CadOperation *op = g_new0(CadOperation, 1);
    op->type = CAD_OPERATION_MUTE_MIC;
    op->callback = mic_reply;
    unused_cad_pulse_mute_mic(TRUE, op);
}

static void mic_notifications(void)
{
    state.source_id = 7;
    state.mic_state = CALL_AUDIO_MIC_OFF;
    mute_request();  // stale cache
#ifdef MIC_EVENTS
    assert(mic_replies == 1 && !mic_success && mic_writes == 1);
#else
    assert(mic_replies == 1 && mic_success && !mic_writes);
#endif
    state.mic_state = CALL_AUDIO_MIC_ON;
    mute_request();  // server refused dispatch
#ifdef MIC_EVENTS
    assert(mic_replies == 2 && !mic_success && mic_writes == 2);
    assert(state.mic_state == CALL_AUDIO_MIC_ON);
    allow_mic = TRUE;
    mute_request();
    assert(mic_cb && mic_replies == 2);
    state.source_id++;
    mic_cb(state.ctx, 1, mic_data);
    mic_cb = NULL;
    assert(mic_replies == 3 && !mic_success && state.mic_state == CALL_AUDIO_MIC_ON);

    pa_source_info info = {.card=3, .index=7, .monitor_of_sink=PA_INVALID_INDEX, .mute=1};
    observe_mic(state.ctx, &info, 0, &state);
    info.index = state.source_id;
    observe_mic(NULL, &info, 0, &state);
    observe_mic(state.ctx, &info, -1, &state);
    info.card++;
    observe_mic(state.ctx, &info, 0, &state);
    info.card--;
    info.monitor_of_sink = 5;
    observe_mic(state.ctx, &info, 0, &state);
    assert(state.mic_state == CALL_AUDIO_MIC_ON);
    info.monitor_of_sink = PA_INVALID_INDEX;
    observe_mic(state.ctx, &info, 0, &state);
    assert(state.mic_state == CALL_AUDIO_MIC_OFF);
    info.mute = 0;
    observe_mic(state.ctx, &info, 0, &state);
    assert(state.mic_state == CALL_AUDIO_MIC_ON);
    mute_request();
    assert(mic_cb && mic_replies == 3);
    mic_cb(state.ctx, 1, mic_data);
    mic_cb = NULL;
    assert(mic_replies == 4 && mic_success && state.mic_state == CALL_AUDIO_MIC_OFF && !refs);
    puts("PASS source changes, stale mute cache, dispatch failure and replaced source");
#else
    assert(mic_replies == 2 && mic_success && mic_writes == 1);
    assert(state.mic_state == CALL_AUDIO_MIC_OFF);
    puts("Reproduced false mute success on stale cache and failed dispatch");
#endif
}
#endif

int main(void)
{
    state.ctx = (pa_context *)&state;
    request(0);
    deliver(0, &card, 1);
    printf("idle hangup: unmute=%d disable=%d\n", unmute, disable);
    reject_set = TRUE;
    request(1);
    deliver(1, &card, 1);
    printf("write refused: success=%d saved=%d\n", results[1] == '1', !!state.saved_hifi);
    reject_set = FALSE;
    request(1);
    deliver(2, NULL, -1);
    printf("lookup error: replies=%d/3\n", replies);
    request(1);
    request(1);
    for (int i = 3; i < queries; ++i)
        deliver(i, &card, 1);
    printf("overlapping entry: writes=%d\n", writes);
#ifdef BASELINE
    assert(unmute == 1 && disable == 1 && replies == 2 && !refused && writes == 2);
    return 0;
#else
    assert(!unmute && !disable && !strcmp(results, "0xx") && !state.saved_hifi && writes == 1);
    request(0);
    request(0);
    request(1);
    assert(queries == 4);
    complete(0, &call, 1);
    assert(queries == 5 && !strcmp(results, "0xx11") && !strcmp(state.saved_hifi, two.name));
    deliver(4, &card, 1);
    assert(!unmute && disable == 1 && queries == 5);
    complete(1, &two, 1);
    assert(!state.saved_hifi && !strcmp(results, "0xx1100"));
    deliver(5, &card, 1);
    complete(2, &call, 1);
    request(1);
    deliver(6, &card, 1);
    assert(!strcmp(results, "0xx110011") && writes == 3 && !strcmp(state.saved_hifi, two.name));

    request(0);
    request(0);
    state.mic_state = CALL_AUDIO_MIC_OFF;
    deliver(7, &card, 1);
    assert(!unmute);  // voice may remain live if the write fails
    complete(3, &two, 0);
    assert(!strcmp(results, "0xx110011xx") && !strcmp(state.saved_hifi, two.name));
    assert(!unmute && state.mic_state == CALL_AUDIO_MIC_OFF);
    puts("muted failed exit: no unmute requests");
    two.available = 0;
    request(0);
    deliver(8, &card, 1);
    complete(4, &one, 1);
    assert(!state.saved_hifi);

    call.available = 0;
    request(1);
    deliver(9, &card, 1);
    call.available = 1;
    request(1);
    deliver(10, &card, -1);
    request(1);
    deliver(11, NULL, 1);
    request(1);
    card.index++;
    deliver(12, &card, 1);
    card.index--;
    card.active_profile2 = NULL;
    request(1);
    deliver(13, &card, 1);
    reject_get = TRUE;
    request(1);
    reject_get = FALSE;
    assert(!strcmp(results, "0xx110011xx0xxxxxx") && writes == 5 && !state.saved_hifi);

    card.active_profile2 = &call;
    headset.available = 1;
    request(0);
    deliver(14, &card, 1);
    complete(5, &headset, 1);
    request(1);
    request(0);
    cancel_modes(&state);
    assert(cancel_count == 1 && !refs && replies == 21);
    request(1);
    deliver(16, &card, 1);
    cancel_modes(&state);
    assert(cancel_count == 2 && !refs && replies == 22 && refused == 13);
    card.active_profile2 = &two;
    state.saved_hifi = g_strdup(one.name);
    request(1);
    deliver(17, &card, 1);
    complete(7, &call, 0);
    assert(!strcmp(state.saved_hifi, one.name) && replies == 23 && refused == 14);
    card.active_profile2 = &call;
    reject_set = TRUE;
    request(0);
    deliver(18, &card, 1);
    assert(!unmute && replies == 24 && refused == 15 && !strcmp(state.saved_hifi, one.name));
    g_clear_pointer(&state.saved_hifi, g_free);
    puts("PASS ordered replies, cleanup, exact restore, fallback, errors and cancellation");

    /* Card already in voice mode before the first dialler request. */
    reject_set = FALSE;
    card.active_profile2 = &two;
    headset.available = 0;
    two.available = 1;
    state.audio_mode = CALL_AUDIO_MODE_DEFAULT;
#ifdef EXTERNAL
    observe_profile(state.ctx, &card, 0, &state);
    assert(!strcmp(state.observed_hifi, two.name));
    card.active_profile2 = &one;
    observe_profile(NULL, &card, 0, &state);
    observe_profile(state.ctx, &card, -1, &state);
    card.index++;
    observe_profile(state.ctx, &card, 0, &state);
    card.index--;
    card.active_profile2 = NULL;
    observe_profile(state.ctx, &card, 0, &state);
    assert(!strcmp(state.observed_hifi, two.name));
#endif
    card.active_profile2 = &call;
#ifdef EXTERNAL
    observe_profile(state.ctx, &card, 0, &state);
    assert(state.audio_mode == CALL_AUDIO_MODE_CALL);
#else
    assert(state.audio_mode == CALL_AUDIO_MODE_DEFAULT);
#endif
    request(1);
    deliver(19, &card, 1);
    assert(writes == 8);
    request(0);
    deliver(20, &card, 1);
#ifdef EXTERNAL
    complete(8, &two, 1);
    assert(!unmute && !refs && replies == 26 && refused == 15);

    /* A third party changed the desktop and then selected voice. */
    state.saved_hifi = g_strdup(two.name);
    state.speaker_state = CALL_AUDIO_SPEAKER_ON;
    card.active_profile2 = &one;
    observe_profile(state.ctx, &card, 0, &state);
    assert(!state.saved_hifi && !strcmp(state.observed_hifi, one.name));
    assert(state.speaker_state == CALL_AUDIO_SPEAKER_OFF);
    card.active_profile2 = &call;
    observe_profile(state.ctx, &card, 0, &state);
    one.available = 0;
    request(0);
    deliver(21, &card, 1);
    complete(9, &two, 1);
    assert(!unmute && !refs && replies == 27 && refused == 15);
    g_clear_pointer(&state.observed_hifi, g_free);
    puts("PASS external call first, exact return, stale notifications and unplug");
    mic_notifications();
#ifdef RECOVERY
    state.card_name = g_strdup("internal");
    state.observed_hifi = g_strdup(two.name);
    remember_route(&state);
    forget_card(&state);
    remember_route(&state);  // repeated failure without a card
    assert(!state.card_name && !state.saved_hifi && !state.observed_hifi);
    state.card_name = g_strdup("internal");
    state.card_id = 17;
    card.index = 17;
    card.active_profile2 = &call;
    state.has_voice_profile = TRUE;
    state.audio_mode = CALL_AUDIO_MODE_CALL;
    resume_route(&state);
    assert(!g_strcmp0(state.saved_hifi, two.name) && !state.resume_card && !state.resume_hifi);
    one.available = 1;
    select_profile(&state, &card, CALL_AUDIO_MODE_DEFAULT);
    assert(!g_strcmp0(state.target_profile, two.name));
    g_clear_pointer(&state.target_profile, g_free);
    two.available = 0;
    select_profile(&state, &card, CALL_AUDIO_MODE_DEFAULT);
    assert(!g_strcmp0(state.target_profile, one.name));
    g_clear_pointer(&state.target_profile, g_free);
    for (int i = 0; i < 2; ++i) {
        g_clear_pointer(&state.observed_hifi, g_free);
        state.observed_hifi = g_strdup(two.name);
        remember_route(&state);
        forget_card(&state);
        state.card_name = g_strdup(i ? "replacement" : "internal");
        state.has_voice_profile = TRUE;
        state.audio_mode = i ? CALL_AUDIO_MODE_CALL : CALL_AUDIO_MODE_DEFAULT;
        resume_route(&state);
        assert(!state.saved_hifi && !state.resume_card && !state.resume_hifi);
        g_free(state.card_name);
        state.card_name = g_strdup("internal");
    }
    forget_card(&state);
#ifdef PROCESS_ROUTE
    {
        g_autofree char *dir = g_dir_make_tmp("cad-owner-XXXXXX", NULL);
        g_autofree char *path = NULL;
        struct stat st;

        assert(dir && g_setenv("XDG_RUNTIME_DIR", dir, TRUE));
        state.card_name = g_strdup("alsa_card.platform-sound");
        state.card_id = 17;
        state.has_voice_profile = TRUE;
        state.audio_mode = CALL_AUDIO_MODE_DEFAULT;
        state.observed_hifi = g_strdup(two.name);
        path = voice_return_file(&state);
        assert(path && !g_file_test(path, G_FILE_TEST_EXISTS));
        observe_profile(state.ctx, &card, 0, &state);
        assert(g_stat(path, &st) == 0 && (st.st_mode & 0777) == 0600);
        forget_card(&state);
        state.card_name = g_strdup("another-card");
        state.audio_mode = CALL_AUDIO_MODE_CALL;
        state.has_voice_profile = TRUE;
        load_return(&state);
        assert(!state.saved_hifi);
        g_free(state.card_name);
        state.card_name = g_strdup("alsa_card.platform-sound");
        state.card_id = 17;
        state.audio_mode = CALL_AUDIO_MODE_DEFAULT;
        load_return(&state);
        assert(!state.saved_hifi);
        state.audio_mode = CALL_AUDIO_MODE_CALL;
        load_return(&state);
        assert(!g_strcmp0(state.saved_hifi, two.name));
        g_clear_pointer(&state.saved_hifi, g_free);
        assert(g_chmod(path, 0644) == 0);
        load_return(&state);
        assert(!state.saved_hifi);
        assert(g_chmod(path, 0600) == 0);
        assert(g_file_set_contents(path, "Voice Call", -1, NULL));
        load_return(&state);
        assert(!state.saved_hifi);
        save_return(&state);
        card.active_profile2 = &one;
        observe_profile(state.ctx, &card, 0, &state);
        assert(!g_file_test(path, G_FILE_TEST_EXISTS));
        forget_card(&state);
        assert(g_rmdir(dir) == 0);
        puts("PASS process replacement, private route, wrong card, desktop and invalid state");
    }
#endif
    puts("PASS route recovery, changed index, unavailable profile, other card and fresh desktop");
#endif
#else
    complete(8, &one, 1);
    puts("Reproduced external call first returning Mic1 instead of Mic2");
#endif
    return 0;
#endif
}
