// SPDX-License-Identifier: GPL-3.0-or-later
// Exercise Phosh's real manager methods with the generated Calls proxy.
// No session bus, caller, sound hardware, screen or proximity service.
#include "calls-dbus.h"

typedef enum {
#include "states.inc"
} PhoshCallState;

typedef GDBusProxy PhoshCall;
G_DEFINE_AUTOPTR_CLEANUP_FUNC (PhoshCall, g_object_unref)
typedef struct {
  GHashTable *calls;
  GListStore *calls_store;
  char *active_call;
  gboolean incoming;
  int added, removed, changed;
} PhoshCallsManager;

// Substitute the UI wrapper with another reference to its managed proxy.
#define phosh_call_new(p) G_DBUS_PROXY (g_object_ref (p))
#define g_object_get(o,key,target,end) (*(target) = g_object_ref (o))
#define g_object_notify_by_pspec(obj,p) (++self->changed)
enum { CALL_ADDED, CALL_REMOVED };
static const guint signals[] = { CALL_ADDED, CALL_REMOVED };
#define g_signal_emit(obj,which,phase,path) \
  ((which) == CALL_ADDED ? ++(obj)->added : ++(obj)->removed)
#include "methods.inc"

static void
change (PhoshCallsManager *self, PhoshDBusCallsCall *obj, guint state, int hint)
{
  GDBusProxy *proxy = G_DBUS_PROXY (obj);
  GVariantBuilder b;
  g_dbus_proxy_set_cached_property (proxy, "State", g_variant_new_uint32 (state));
  if (hint >= 0) {
    g_variant_builder_init (&b, G_VARIANT_TYPE_VARDICT);
    g_variant_builder_add (&b, "{sv}", "ui-active", g_variant_new_boolean (hint != 0));
    g_dbus_proxy_set_cached_property (proxy, "Hints", g_variant_builder_end (&b));
  }
  sync_call (self, obj);
}

static PhoshDBusCallsCall *
make_call (const char *path)
{
  return g_object_new (PHOSH_DBUS_TYPE_CALLS_CALL_PROXY,
                       "g-object-path", path,
                       "g-interface-name", "org.gnome.Calls.Call", NULL);
}

static void
drop (PhoshCallsManager *self, const char *path)
{
  g_autoptr (GDBusObjectSkeleton) object = g_dbus_object_skeleton_new (path);
  on_call_obj_removed (self, G_DBUS_OBJECT (object));
}

int main (void)
{
  g_autoptr (GHashTable) calls = g_hash_table_new_full (g_str_hash, g_str_equal, g_free, NULL);
  g_autoptr (GListStore) store = g_list_store_new (G_TYPE_DBUS_PROXY);
  PhoshCallsManager manager = { .calls = calls, .calls_store = store };
  PhoshCallsManager *m = &manager;
  g_autoptr (PhoshDBusCallsCall) a = make_call ("/a");
  g_autoptr (PhoshDBusCallsCall) b = make_call ("/b");
  g_autoptr (PhoshDBusCallsCall) c = make_call ("/c");

  change (m, a, 5, 0);
  change (m, a, 7, 0);
  drop (m, "/a");
  change (m, c, 7, 1);
  drop (m, "/c");
  g_assert_cmpint (m->added + m->removed + m->changed, ==, 0);

  change (m, a, 5, 0);
  change (m, a, 5, 1);
  change (m, a, 5, 1);
  g_assert_true (m->incoming);
  g_assert_cmpint (m->added, ==, 1);
  change (m, a, 1, 1);
  g_assert_false (m->incoming);
  change (m, b, 5, 0);
  g_assert_cmpstr (m->active_call, ==, "/a");
  change (m, b, 1, 0);
  g_assert_cmpstr (m->active_call, ==, "/b");
  change (m, b, 2, 1);
  g_assert_cmpstr (m->active_call, ==, "/a");
  change (m, c, 5, -1);
  g_assert_true (m->incoming);
  change (m, a, 1, 1);
  g_assert_cmpstr (m->active_call, ==, "/c");
  drop (m, "/c");
  g_assert_false (m->incoming);
  g_assert_cmpstr (m->active_call, ==, "/a");
  change (m, a, 7, 1);
  g_assert_cmpstr (m->active_call, ==, "/b");
  drop (m, "/a");
  drop (m, "/a");
  drop (m, "/b");
  g_assert_null (m->active_call);
  g_assert_cmpint (m->added, ==, 3);
  g_assert_cmpint (m->removed, ==, 3);
  g_assert_cmpint (m->changed, ==, 7);
  g_assert_cmpuint (g_hash_table_size (calls), ==, 0);
  g_assert_cmpuint (g_list_model_get_n_items (G_LIST_MODEL (store)), ==, 0);
  g_print ("PASS cancellation, late visibility, early answer, held, legacy, overlap and cleanup\n");
  return 0;
}
