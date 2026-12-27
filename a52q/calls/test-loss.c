// SPDX-License-Identifier: GPL-3.0-or-later
// Private empty server only. No desktop routing, no D-Bus, no ALSA.
#include <assert.h>
#include "loss-pulse.c"

static CadPulse state = {.card_id = 3, .source_id = 7, .sink_id = 8,
                         .audio_mode = CALL_AUDIO_MODE_DEFAULT,
                         .mic_state = CALL_AUDIO_MIC_OFF, .has_voice_profile = TRUE};
static int replies[3];

CadPulse *cad_pulse_get_default(void) { return &state; }
GType cad_manager_get_type(void) { abort(); }
void cad_manager_disable_routing(CadManager *m) { abort(); }
void g_object_set(gpointer obj, const gchar *property, ...) {}

static void reply(CadOperation *op)
{
    assert(!op->success);
    assert(++replies[op->type] == 1);
}

static CadOperation *request(CadOperationType type)
{
    CadOperation *op = g_new0(CadOperation, 1);
    op->type = type;
    op->callback = reply;
    return op;
}

int main(int argc, char **argv)
{
    const char *path = g_getenv("PULSE_SERVER");
    g_autofree char *cwd = g_get_current_dir();
    g_autofree char *expected = g_strconcat("unix:", cwd, "/pulse/native", NULL);
    assert(argc == 2 && !g_strcmp0(path, expected) && g_str_has_prefix(cwd, "/run/user/"));
    state.loop = pa_glib_mainloop_new(NULL);
    state.ctx = pa_context_new(pa_glib_mainloop_get_api(state.loop), "isolated-loss");
    assert(pa_context_connect(state.ctx, path, PA_CONTEXT_NOAUTOSPAWN, NULL) == 0);
    while (pa_context_get_state(state.ctx) != PA_CONTEXT_READY) {
        assert(PA_CONTEXT_IS_GOOD(pa_context_get_state(state.ctx)));
        g_main_context_iteration(NULL, TRUE);
    }
    pa_context_set_state_callback(state.ctx, pulse_state_cb, &state);
    state.observed_hifi = g_strdup("HiFi");
    state.speaker_port = g_strdup("Speaker");
    state.source_ports = g_hash_table_new(g_str_hash, g_str_equal);
    state.sink_ports = g_hash_table_new(g_str_hash, g_str_equal);
    cad_pulse_mute_mic(TRUE, request(CAD_OPERATION_MUTE_MIC));
    cad_pulse_enable_speaker(TRUE, request(CAD_OPERATION_ENABLE_SPEAKER));
    cad_pulse_select_mode(CALL_AUDIO_MODE_CALL, request(CAD_OPERATION_SELECT_MODE));
    assert(!replies[0] && !replies[1] && !replies[2]);
    if (!strcmp(argv[1], "disconnect")) {
        pa_context_disconnect(state.ctx);
    } else if (!strcmp(argv[1], "card")) {
        changed_cb(state.ctx, PA_SUBSCRIPTION_EVENT_CARD | PA_SUBSCRIPTION_EVENT_REMOVE, 3, &state);
    } else {
        assert(!strcmp(argv[1], "endpoints"));
        changed_cb(state.ctx, PA_SUBSCRIPTION_EVENT_SOURCE | PA_SUBSCRIPTION_EVENT_REMOVE, 7, &state);
        changed_cb(state.ctx, PA_SUBSCRIPTION_EVENT_SINK | PA_SUBSCRIPTION_EVENT_REMOVE, 8, &state);
        assert(!replies[0]);
        while (!replies[0])
            g_main_context_iteration(NULL, TRUE);
    }
    printf("%s replies mode=%d speaker=%d mic=%d stale=%d\n", argv[1], replies[0],
           replies[1], replies[2], state.source_id >= 0 || state.sink_id >= 0);
#ifdef BEFORE
    assert(replies[0] && !replies[1] && !replies[2] && state.source_id == 7);
#else
    assert(replies[0] && replies[1] && replies[2] && !state.pending);
    assert(state.source_id < 0 && state.sink_id < 0 && !state.source_ports && !state.sink_ports);
    assert(!state.speaker_port && state.mic_state == CALL_AUDIO_MIC_UNKNOWN);
    if (strcmp(argv[1], "endpoints")) {
        assert(state.card_id < 0 && !state.has_voice_profile && !state.observed_hifi);
        assert(state.audio_mode == CALL_AUDIO_MODE_UNKNOWN);
        pa_source_info source = {.index=9, .card=PA_INVALID_INDEX, .monitor_of_sink=PA_INVALID_INDEX};
        pa_sink_info sink = {.index=10, .card=PA_INVALID_INDEX};
        process_new_source(&state, &source);
        process_new_sink(&state, &sink);
        assert(state.source_id < 0 && state.sink_id < 0);
    }
    pulseaudio_cleanup(&state);
    assert(!state.ctx && !state.retry_id);
    pa_glib_mainloop_free(state.loop);
#endif
    return 0;
}
