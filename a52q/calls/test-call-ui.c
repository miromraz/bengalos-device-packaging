// SPDX-License-Identifier: GPL-3.0-or-later
// Link with the bundled libcall-ui and its dummy-call.c. Never link to the modem.
#include <call-ui.h>
#if GTK_MAJOR_VERSION == 4
#include <adwaita.h>
#else
#include <handy.h>
#endif
#include "dummy-call.h"
#include <libcallaudio.h>
#include <string.h>

typedef struct {
  CallAudioCallback callback;
  gpointer data;
  gboolean target;
} Reply;

static Reply pending[2];
static gboolean reject_start;
static guint requests;
static guint criticals;
static gboolean applied[2];

static gdouble elapsed (CuiCall *call) { return 1.0; }

gboolean call_audio_is_inited (void) { return TRUE; }
gboolean call_audio_init (GError **err) { return TRUE; }
void call_audio_deinit (void) {}
CallAudioMicState call_audio_get_mic_state (void) {
  return applied[0] ? CALL_AUDIO_MIC_OFF : CALL_AUDIO_MIC_ON;
}
CallAudioSpeakerState call_audio_get_speaker_state (void) {
  return applied[1] ? CALL_AUDIO_SPEAKER_ON : CALL_AUDIO_SPEAKER_OFF;
}

gboolean
call_audio_select_mode_async (CallAudioMode mode, CallAudioCallback cb, gpointer data)
{
  cb (TRUE, NULL, data);
  return TRUE;
}

static gboolean
submit (int i, gboolean target, CallAudioCallback cb, gpointer data)
{
  requests++;
  if (reject_start)
    return FALSE;
  g_assert_null (pending[i].callback);
  pending[i] = (Reply){ cb, data, target };
  return TRUE;
}

gboolean call_audio_mute_mic_async (gboolean v, CallAudioCallback cb, gpointer data) {
  return submit (0, v, cb, data);
}
gboolean call_audio_enable_speaker_async (gboolean v, CallAudioCallback cb, gpointer data) {
  return submit (1, v, cb, data);
}

static void
reply (int i, gboolean accept, gboolean transport_error)
{
  Reply r = pending[i];
  g_assert_nonnull (r.callback);
  pending[i] = (Reply){0};
  if (accept)
    applied[i] = r.target;
  r.callback (accept, transport_error ?
              g_error_new_literal (G_IO_ERROR, G_IO_ERROR_FAILED, "fixture") : NULL, r.data);
}

static void
count_criticals (const char *domain, GLogLevelFlags level, const char *msg, gpointer data)
{
  g_print ("critical %s\n", msg);
  criticals++;
}

int
main (int argc, char **argv)
{
  CuiDummyCall *one, *two;
  CuiCallDisplay *display;
  GtkToggleButton *button[2];
  const char *names[] = { "mute", "speaker" };
  gboolean baseline = argc == 2 && !strcmp (argv[1], "before");

#if GTK_MAJOR_VERSION == 4
  adw_init ();
#else
  gtk_init (&argc, &argv);
  hdy_init ();
#endif
  cui_init (FALSE);
  if (baseline)
    g_log_set_handler ("Cui", G_LOG_LEVEL_CRITICAL, count_criticals, NULL);
  one = cui_dummy_call_new ();
  two = cui_dummy_call_new ();
  /* Neither release implements the active-time getter in its dummy. */
  CUI_CALL_GET_IFACE (one)->get_active_time = elapsed;
  cui_dummy_call_set_state (one, CUI_CALL_STATE_ACTIVE);
  cui_dummy_call_set_state (two, CUI_CALL_STATE_ACTIVE);
  display = g_object_ref_sink (cui_call_display_new (CUI_CALL (one)));
  g_assert_cmpuint (criticals, ==, 0);
  for (int i = 0; i < 2; i++) {
    button[i] = GTK_TOGGLE_BUTTON (gtk_widget_get_template_child (GTK_WIDGET (display),
                                                                 CUI_TYPE_CALL_DISPLAY, names[i]));
    g_assert_true (GTK_IS_TOGGLE_BUTTON (button[i]));
    g_assert_false (gtk_toggle_button_get_active (button[i]));
    gtk_toggle_button_set_active (button[i], TRUE);
    g_assert_true (pending[i].target);
    g_assert_cmpint (gtk_toggle_button_get_active (button[i]), ==, baseline);
    reply (i, FALSE, FALSE);
    g_assert_cmpint (gtk_toggle_button_get_active (button[i]), ==, baseline);
    g_assert_true (gtk_widget_get_sensitive (GTK_WIDGET (button[i])));
    g_assert_cmpuint (requests, ==, i + 1);
  }
  if (baseline) {
    g_assert_cmpuint (criticals, ==, 2);
    g_print ("BEFORE GTK%d two stale buttons and two criticals\n", GTK_MAJOR_VERSION);
    return 0;
  }
  for (int i = 0; i < 2; i++) {
    gtk_toggle_button_set_active (button[i], TRUE);
    g_assert_false (gtk_widget_get_sensitive (GTK_WIDGET (button[i])));
    reply (i, TRUE, FALSE);
    g_assert_true (gtk_toggle_button_get_active (button[i]));
    gtk_toggle_button_set_active (button[i], FALSE);
    reply (i, FALSE, TRUE);
    g_assert_true (gtk_toggle_button_get_active (button[i]));
    reject_start = TRUE;
    gtk_toggle_button_set_active (button[i], FALSE);
    reject_start = FALSE;
    g_assert_true (gtk_toggle_button_get_active (button[i]));
    g_assert_true (gtk_widget_get_sensitive (GTK_WIDGET (button[i])));
    gtk_toggle_button_set_active (button[i], FALSE);
    reply (i, TRUE, FALSE);
    g_assert_false (gtk_toggle_button_get_active (button[i]));
  }
  g_assert_cmpuint (requests, ==, 10);
  gtk_toggle_button_set_active (button[0], TRUE);
  gtk_toggle_button_set_active (button[1], TRUE);
  Reply old = pending[0];
  pending[0] = (Reply){0};
  cui_call_display_set_call (display, CUI_CALL (two));
  g_assert_false (gtk_toggle_button_get_active (button[0]));
  g_assert_true (gtk_widget_get_sensitive (GTK_WIDGET (button[0])));
  gtk_toggle_button_set_active (button[0], TRUE);
  old.callback (TRUE, NULL, old.data);
  g_assert_false (gtk_toggle_button_get_active (button[0]));
  g_assert_false (gtk_widget_get_sensitive (GTK_WIDGET (button[0])));
  reply (0, TRUE, FALSE);
  g_assert_true (gtk_widget_get_sensitive (GTK_WIDGET (button[0])));
  g_assert_cmpuint (requests, ==, 13);
  cui_call_display_set_call (display, NULL);
#if GTK_MAJOR_VERSION == 3
  gtk_widget_destroy (GTK_WIDGET (display));
#endif
  g_object_unref (display);
  reply (1, FALSE, FALSE);
  g_object_unref (one);
  g_object_unref (two);
  cui_uninit ();
  g_print ("PASS GTK%d refusals, transport errors, start failures, accepted changes, replacement and teardown\n",
           GTK_MAJOR_VERSION);
  return 0;
}
