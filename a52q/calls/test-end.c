// SPDX-License-Identifier: GPL-3.0-or-later
// Real GLib timers, refcounts, stores and hash table. No network or provider.
#include <gio/gio.h>
typedef enum {
  CUI_CALL_STATE_ACTIVE = 1, CUI_CALL_STATE_HELD = 2,
  CUI_CALL_STATE_INCOMING = 5, CUI_CALL_STATE_DISCONNECTED = 7
} CuiCallState;
typedef CuiCallState CallsCallState;
typedef struct { CuiCallState state; gboolean local; } CallsCall;
typedef struct {
  GObject parent;
  CallsCall *call;
  CuiCallState state;
  gboolean ui_active, removed;
  guint timer_id, set_active_id;
  GTimer *timer;
  double active_time;
  GHashTable *calls;
} CallsUiCallData;
typedef GObjectClass CallsUiCallDataClass;
typedef CallsUiCallData CuiCall;
G_DEFINE_AUTOPTR_CLEANUP_FUNC (CuiCall, g_object_unref)
typedef CallsUiCallData CallsManager;
typedef struct { GListStore *unanswered; } CallsNotifier;
typedef struct { GListStore *objs; } CallsDBusManager;
typedef void CallsOrigin;
typedef void LfbEvent;
G_DEFINE_TYPE (CallsUiCallData, calls_ui_call_data, G_TYPE_OBJECT)
static void calls_ui_call_data_class_init (CallsUiCallDataClass *klass) {}
static void calls_ui_call_data_init (CallsUiCallData *self) {}
#define CALLS_IS_UI_CALL_DATA(o) G_IS_OBJECT (o)
#define CALLS_UI_CALL_DATA(o) ((CallsUiCallData *)(o))
#define CALLS_IS_CALL(o) ((o) != NULL)
#define CALLS_IS_ORIGIN(o) ((o) != NULL)
#define CALLS_IS_MANAGER(o) G_IS_OBJECT (o)
#define CALLS_IS_NOTIFIER(o) ((o) != NULL)
#define CUI_IS_CALL(o) G_IS_OBJECT (o)
#define calls_call_get_we_hung_up(o) ((o)->local)
#define calls_call_get_state(o) ((o)->state)
#define calls_call_get_id(o) "dummy"
#define calls_call_state_to_cui_call_state(s) (s)
#define cui_call_state_to_string(state) ((void) (state), "state")
#define g_object_notify_by_pspec(obj, prop) ((void) 0)
#define g_signal_emit(obj, signal, phase, ...) ((void) (obj))
#define lfb_is_initted() FALSE
#define lfb_event_new(name) NULL
#define lfb_event_trigger_feedback_async(event, a, b, c) ((void) event)
#define calls_ui_call_data_get_silenced(o) FALSE
enum { PROP_ACTIVE_TIME, PROP_SILENCED };
static guint missed;
static void notify (CallsNotifier *n, CuiCall *call) { missed++; }
static void set_ui_active (CallsUiCallData *s, gboolean active) { s->ui_active = active; }
static gboolean on_timer_ticked (gpointer data) { return G_SOURCE_CONTINUE; }
#include "methods.inc"

static void test_removal (CuiCallState initial)
{
  CallsCall provider = { initial, FALSE };
  CallsManager *manager = g_object_new (calls_ui_call_data_get_type (), NULL);
  CallsUiCallData *ui = g_object_new (calls_ui_call_data_get_type (), NULL);
  ui->call = &provider;
  manager->calls = g_hash_table_new_full (NULL, NULL, NULL, g_object_unref);
  g_hash_table_insert (manager->calls, &provider, ui);
  on_notify_state (ui);
  if (initial == CUI_CALL_STATE_INCOMING)
    schedule (ui);
  gpointer remaining = ui;
  g_object_add_weak_pointer (G_OBJECT (ui), &remaining);
  remove_call (manager, &provider, NULL, manager);
  g_assert_cmpint (provider.state, ==, initial);
#ifdef OLD
  g_assert_cmpint (ui->state, ==, initial);
  if (initial == CUI_CALL_STATE_INCOMING) {
    g_main_context_iteration (NULL, TRUE);
    g_assert_true (ui->ui_active);
  }
  set_state (ui, CUI_CALL_STATE_DISCONNECTED);
#else
  g_assert_cmpint (ui->state, ==, CUI_CALL_STATE_DISCONNECTED);
  g_assert_false (ui->ui_active);
  g_assert_cmpuint (ui->timer_id, ==, 0);
  g_assert_cmpuint (ui->set_active_id, ==, 0);
  remove_call (manager, &provider, NULL, manager);
  provider.state = CUI_CALL_STATE_ACTIVE;
  on_notify_state (ui);
  g_assert_cmpint (ui->state, ==, CUI_CALL_STATE_DISCONNECTED);
#endif
  g_assert_cmpuint (g_hash_table_size (manager->calls), ==, 1);
  g_main_context_iteration (NULL, TRUE);
  g_assert_cmpuint (g_hash_table_size (manager->calls), ==, 0);
  g_assert_null (remaining);
  g_hash_table_unref (manager->calls);
  g_object_unref (manager);
}

static void test_objects (void)
{
  CallsDBusManager bus = { g_list_store_new (G_TYPE_OBJECT) };
  CallsNotifier n = { g_list_store_new (G_TYPE_OBJECT) };
  CallsCall provider = { CUI_CALL_STATE_INCOMING, FALSE };
  CallsUiCallData *ui = g_object_new (calls_ui_call_data_get_type (), NULL);
  ui->call = &provider;
  for (int i = 0; i < 2; i++) {
    provider.local = i;
    g_list_store_append (n.unanswered, ui);
    state_changed_cb (&n, CUI_CALL_STATE_DISCONNECTED, CUI_CALL_STATE_INCOMING, ui);
    g_assert_cmpuint (g_list_model_get_n_items (G_LIST_MODEL (n.unanswered)), ==, 0);
  }
  g_object_unref (n.unanswered);
  export_call (&bus, G_OBJECT (ui));
  gpointer remaining = ui;
  g_object_add_weak_pointer (G_OBJECT (ui), &remaining);
  g_object_unref (ui);
  g_assert_nonnull (remaining);
  GObject *object = g_list_model_get_item (G_LIST_MODEL (bus.objs), 0);
  g_list_store_remove_all (bus.objs);
  g_object_unref (object);
#ifdef OLD
  g_assert_cmpuint (missed, ==, 2);
  g_assert_nonnull (remaining);
  g_object_unref (object); // leaked original reference
#else
  g_assert_cmpuint (missed, ==, 1);
#endif
  g_assert_null (remaining);
  g_object_unref (bus.objs);
}

static void test_elapsed (void)
{
  CallsUiCallData ui = { .active_time = 3.5 };
  GValue value = G_VALUE_INIT;
  g_value_init (&value, G_TYPE_DOUBLE);
#ifdef OLD
  g_test_expect_message ("GLib-GObject", G_LOG_LEVEL_CRITICAL, "*g_value_set_boolean*");
#endif
  get_time (&ui, &value);
  g_test_assert_expected_messages ();
  g_assert_cmpfloat (g_value_get_double (&value), ==, 3.5);
  g_value_unset (&value);
}

int main (int argc, char **argv)
{
  g_test_init (&argc, &argv, NULL);
  test_removal (CUI_CALL_STATE_INCOMING);
  test_removal (CUI_CALL_STATE_ACTIVE);
  test_removal (CUI_CALL_STATE_HELD);
  test_removal (CUI_CALL_STATE_DISCONNECTED);
  test_objects ();
  test_elapsed ();
#ifdef OLD
  g_print ("Reproduced stale state, delayed alert, false missed call, retained object and elapsed-time critical\n");
#else
  g_print ("PASS incoming, active, held, ended, duplicate, stale notification, decline, release and elapsed time\n");
#endif
  return 0;
}
