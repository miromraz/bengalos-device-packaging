/* Extracted GTK callbacks with real GLib notification, timer and ref handling.
 * The label, state model, media service and the elapsed-time display are stubs.
 */
#include <gio/gio.h>

typedef enum {
  CUI_CALL_STATE_ACTIVE = 1, CUI_CALL_STATE_HELD = 2,
  CUI_CALL_STATE_INCOMING = 5, CUI_CALL_STATE_DISCONNECTED = 7
} CuiCallState;
typedef struct {
  GObject parent;
  CuiCallState state;
  gboolean ui_active;
  guint timer_id, set_active_id;
  GTimer *timer;
} CallsUiCallData;
typedef GObjectClass CallsUiCallDataClass;
typedef CallsUiCallData CuiCall;
typedef struct { const char *status; } CallsCallSelectorItem;
G_DEFINE_TYPE (CallsUiCallData, calls_ui_call_data, G_TYPE_OBJECT)
static GParamSpec *state_property;
static void get_state (GObject *object, guint id, GValue *value, GParamSpec *pspec)
{
  g_value_set_int (value, ((CuiCall *) object)->state);
}
static void calls_ui_call_data_class_init (CallsUiCallDataClass *klass)
{
  klass->get_property = get_state;
  state_property = g_param_spec_int ("state", "state", "state", 0, 7, 0, G_PARAM_READABLE);
  g_object_class_install_property (klass, 1, state_property);
}
static void calls_ui_call_data_init (CallsUiCallData *self)
{
  self->state = CUI_CALL_STATE_INCOMING;
}
#define CALLS_IS_UI_CALL_DATA(o) G_IS_OBJECT (o)
#define gtk_label_set_text(label, value) ((label) = (value))
#define cui_call_get_state(call) ((call)->state)
#define g_object_notify_by_pspec(obj, prop) g_object_notify ((obj), "state")
#define g_signal_emit(obj, signal, phase, a, b) ((void) (b))
static const char *cui_call_state_to_string (CuiCallState state)
{
  switch (state) {
  case CUI_CALL_STATE_ACTIVE: return "active";
  case CUI_CALL_STATE_HELD: return "held";
  case CUI_CALL_STATE_INCOMING: return "incoming";
  case CUI_CALL_STATE_DISCONNECTED: return "ended";
  default: return "unknown";
  }
}
static void set_ui_active (CallsUiCallData *self, gboolean active) { self->ui_active = active; }
static gboolean on_timer_ticked (gpointer data) { return G_SOURCE_CONTINUE; }

typedef struct { gboolean owns_voice_route; } CuiCallDisplay;
#define CALL_AUDIO_MODE_CALL 1
#define CALL_AUDIO_MODE_DEFAULT 0
#define call_audio_is_inited() TRUE
typedef void (*Reply) (gboolean, GError *, gpointer);
typedef struct { int mode; Reply done; gpointer data; } Request;
static Request requests[16];
static int count;
static gboolean accept = TRUE;
static inline gboolean call_audio_select_mode_async (int mode, Reply done, gpointer data)
{
  if (!accept) return FALSE;
  g_assert_cmpint (count, <, G_N_ELEMENTS (requests));
  requests[count++] = (Request) { mode, done, data };
  return TRUE;
}
static inline void on_libcallaudio_async_finished (gboolean ok, GError *err, gpointer data)
{
  g_clear_error (&err);
}
#define CALL_AUDIO_MODE_UNKNOWN 255
static guint reported_mode G_GNUC_UNUSED = CALL_AUDIO_MODE_DEFAULT;
#define call_audio_get_audio_mode() (reported_mode)
/* Deliver simulated GetAll results directly. Never open a desktop bus. */
#define g_dbus_connection_call_finish(bus, result, error) ((GVariant *) (result))
#define g_bus_get_sync(type, cancellable, error) (abort (), NULL)
#include "methods.inc"

#ifdef INTERRUPTED
static void deliver (guint mode, gpointer generation)
{
  GVariantBuilder dict;
  GVariant *reply;
  g_variant_builder_init (&dict, G_VARIANT_TYPE_VARDICT);
  g_variant_builder_add (&dict, "{sv}", "AudioMode", g_variant_new_uint32 (mode));
  reply = g_variant_ref_sink (g_variant_new ("(a{sv})", &dict));
  voice_mode_read (NULL, (GAsyncResult *) reply, generation);
}

static void lost (Request request)
{
  request.done (FALSE, g_error_new_literal (G_DBUS_ERROR, G_DBUS_ERROR_NO_REPLY, "lost"),
                request.data);
  g_assert_cmpuint (voice_retry_id, !=, 0);
}

static void check_interruption (void)
{
  CuiCallDisplay a = { 0 }, b = { 0 };
  count = 0;
  set_voice_route (&a, TRUE);
  lost (requests[0]);
  set_voice_route (&b, TRUE);
  set_voice_route (&a, FALSE);
  g_assert_cmpint (count, ==, 1);
  g_clear_handle_id (&voice_retry_id, g_source_remove);
  deliver (255, requests[0].data);
  g_assert_cmpuint (voice_retry_id, !=, 0);
  g_clear_handle_id (&voice_retry_id, g_source_remove);
  deliver (0, requests[0].data);
  g_assert_cmpint (count, ==, 2);
  g_assert_cmpint (requests[1].mode, ==, 1);
  lost (requests[1]);
  set_voice_route (&b, FALSE);
  g_assert_cmpuint (voice_retry_id, ==, 0);
  deliver (0, requests[1].data);  /* Late reply after final hang-up */
  g_assert_cmpint (count, ==, 3);
  g_assert_cmpint (requests[2].mode, ==, 0);
  lost (requests[2]);
  set_voice_route (&a, TRUE);
  deliver (1, requests[2].data);  /* Late desktop retry during new call */
  g_assert_cmpuint (voice_retry_id, ==, 0);
  g_assert_cmpint (count, ==, 4);
  lost (requests[3]);
  g_clear_handle_id (&voice_retry_id, g_source_remove);
  deliver (1, requests[3].data);
  g_assert_cmpint (count, ==, 4);
  set_voice_route (&a, FALSE);
  reported_mode = 255;
  requests[4].done (FALSE, NULL, requests[4].data);
  g_assert_cmpuint (voice_retry_id, !=, 0);
  for (int i = 0; i < 6; i++) {
    g_clear_handle_id (&voice_retry_id, g_source_remove);
    deliver (255, requests[4].data);
  }
  g_assert_cmpuint (voice_retry_id, ==, 0);
  g_assert_cmpint (count, ==, 5);
  g_print ("Interrupted entry, survivor, stale replies, applied write and retry limit passed\n");
}
#endif

static void check_delay (CuiCallState state)
{
  CallsCallSelectorItem item = { 0 };
  CallsUiCallData *call = g_object_new (calls_ui_call_data_get_type (), NULL);
  gpointer remaining = call;
  g_object_add_weak_pointer (G_OBJECT (call), &remaining);
  g_signal_connect_swapped (call, "notify::state", G_CALLBACK (call_state_changed_cb), &item);
  schedule (call);
  if (state == CUI_CALL_STATE_INCOMING) {
    g_main_context_iteration (NULL, TRUE);
    g_assert_true (call->ui_active);
    g_assert_cmpuint (call->set_active_id, ==, 0);
  } else {
    set_state (call, state);
#ifdef PATCHED
    g_assert_cmpstr (item.status, ==, cui_call_state_to_string (state));
    g_assert_cmpint (call->ui_active, ==, state != CUI_CALL_STATE_DISCONNECTED);
    g_assert_cmpuint (call->set_active_id, ==, 0);
#else
    g_assert_cmpstr (item.status, ==, "unknown");
    g_assert_false (call->ui_active);
#endif
  }
  set_state (call, CUI_CALL_STATE_DISCONNECTED);
  g_object_unref (call);
#ifndef PATCHED
  if (state != CUI_CALL_STATE_INCOMING) {
    g_assert_nonnull (remaining);
    g_object_unref (remaining);
  }
#endif
  g_assert_null (remaining);
}

int main (void)
{
  check_delay (CUI_CALL_STATE_ACTIVE);
  check_delay (CUI_CALL_STATE_HELD);
  check_delay (CUI_CALL_STATE_DISCONNECTED);
  check_delay (CUI_CALL_STATE_INCOMING);
#ifdef PATCHED
  CuiCallDisplay a = { 0 }, b = { 0 };
  for (int i = 0; i < 2; i++) {
    count = 0;
    set_voice_route (&a, TRUE);
    set_voice_route (&a, TRUE);
    set_voice_route (&b, TRUE);
    set_voice_route (i ? &a : &b, FALSE);
    set_voice_route (i ? &a : &b, FALSE);
    g_assert_cmpint (count, ==, 1);
    set_voice_route (i ? &b : &a, FALSE);
    g_assert_cmpint (count, ==, 2);
    g_assert_cmpint (requests[0].mode, ==, 1);
    g_assert_cmpint (requests[1].mode, ==, 0);
    g_assert_cmpuint (voice_users, ==, 0);
  }
  accept = FALSE;
  set_voice_route (&a, TRUE);
  accept = TRUE;
  set_voice_route (&a, TRUE);
  g_assert_cmpint (count, ==, 3);
  requests[0].done (FALSE, NULL, requests[0].data);
  set_voice_route (&a, TRUE);
  g_assert_cmpint (count, ==, 3);
  requests[2].done (FALSE, NULL, requests[2].data);
  set_voice_route (&a, TRUE);
  g_assert_cmpint (count, ==, 4);
  set_voice_route (&a, FALSE);
  g_assert_cmpuint (voice_users, ==, 0);
#ifdef INTERRUPTED
  check_interruption ();
#endif
  g_print ("Patched selector, timer, release, shared mode and retry checks passed\n");
#else
  g_print ("Original wrong status, delayed active/held and cancelled reference reproduced\n");
#endif
  return 0;
}
