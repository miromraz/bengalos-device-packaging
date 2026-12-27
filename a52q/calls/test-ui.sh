#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Arguments are the Calls trees after end.patch and after ui.patch.
# Model the provider and its shared contact cache with GObjects. Use the
# actual UI methods, GLib notify signals, weak pointers and disposal.
set -euo pipefail
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
cat >"$tmp/probe.c" <<'C'
#include <gio/gio.h>

typedef GObject CallsCall;
typedef GObject CallsBestMatch;
typedef GHashTable CallsManager;
typedef GHashTable CallsContactsProvider;
typedef int CuiCallState;
typedef int CuiCallType;
typedef struct _CallsUiCallData CallsUiCallData;
typedef GObjectClass CallsUiCallDataClass;
typedef CallsUiCallData CuiCall;
#include "struct.inc"
G_DEFINE_TYPE (CallsUiCallData, calls_ui_call_data, G_TYPE_OBJECT)

enum { PROP_0, PROP_ID, PROP_DISPLAY_NAME, PROP_AVATAR_ICON, PROP_FAVOURITE,
       PROP_ENCRYPTED, PROP_NAME, PROP_AVATAR, PROP_HAS_INDIVIDUAL, PROP_COUNT };
static GParamSpec *props[PROP_COUNT];
static GHashTable *contacts;
static guint lookups;
static CallsBestMatch *
calls_contacts_provider_lookup_id (CallsContactsProvider *provider, const char *id)
{
  lookups++;
  return g_object_ref (g_hash_table_lookup (provider, id ? id : ""));
}

#define CALLS_IS_UI_CALL_DATA(o) G_IS_OBJECT (o)
#define CALLS_UI_CALL_DATA(o) ((CallsUiCallData *) (o))
#define CALLS_IS_CALL(o) G_IS_OBJECT (o)
#define calls_call_get_call_type(o) 0
#define calls_call_get_id(o) g_object_get_data (o, "id")
#define calls_call_get_name(o) g_object_get_data (o, "name")
#define calls_best_match_has_individual(o) (g_object_get_data (o, "individual") != NULL)
#define calls_best_match_get_name(o) g_object_get_data (o, "name")
#define calls_best_match_is_favourite(o) (g_object_get_data (o, "favourite") != NULL)
#define calls_manager_get_default() contacts
#define calls_manager_get_contacts_provider(m) (m)
#define CUI_CALL_STATE_DISCONNECTED 7
static void set_state (CallsUiCallData *self, int state) { self->state = state; }
static void on_notify_state (CallsUiCallData *self) {}
#include "methods.inc"

static void calls_ui_call_data_init (CallsUiCallData *self) {}
static void dummy_get (GObject *o, guint i, GValue *v, GParamSpec *p) {}
static void calls_ui_call_data_class_init (CallsUiCallDataClass *klass)
{
  const char *names[] = { NULL, "id", "display-name", "avatar-icon", "favourite",
                          "encrypted", "name", "avatar", "has-individual" };
  klass->dispose = calls_ui_call_data_dispose;
  klass->get_property = dummy_get;
  for (int i = 1; i < PROP_COUNT; i++)
    props[i] = g_param_spec_string (names[i], NULL, NULL, NULL, G_PARAM_READABLE);
  g_object_class_install_properties (klass, PROP_COUNT, props);
}

static guint events[PROP_COUNT];
static void observe (GObject *ui, GParamSpec *prop, gpointer data)
{
  events[prop->param_id]++;
}

static void check_events (guint id, guint name, guint avatar, guint favourite)
{
  g_assert_cmpuint (events[PROP_ID], ==, id);
  g_assert_cmpuint (events[PROP_DISPLAY_NAME], ==, name);
  g_assert_cmpuint (events[PROP_AVATAR_ICON], ==, avatar);
  g_assert_cmpuint (events[PROP_FAVOURITE], ==, favourite);
  memset (events, 0, sizeof events);
}

static void change (GObject *obj, const char *key, const char *value)
{
  g_object_set_data_full (obj, key, g_strdup (value), g_free);
  g_object_notify (obj, key);
}

static void check_party (CuiCall *ui, const char *id, const char *name, gboolean favourite)
{
  g_assert_cmpstr (calls_ui_call_data_get_id (ui), ==, id);
  g_assert_cmpstr (calls_ui_call_data_get_display_name (ui), ==, name);
  g_assert_cmpint (calls_ui_call_data_get_favourite (ui), ==, favourite);
}

int main (void)
{
  GType type = calls_ui_call_data_get_type ();
  GObject *call = g_object_new (type, NULL);
  GObject *unknown = g_object_new (type, NULL);
  GObject *known = g_object_new (type, NULL);
  GObject *other = g_object_new (type, NULL);
  CuiCall *ui = g_object_new (type, NULL);
  gpointer remaining[] = { call, unknown, known, other, ui };

  for (int i = 0; i < G_N_ELEMENTS (remaining); i++)
    g_object_add_weak_pointer (remaining[i], &remaining[i]);
  contacts = g_hash_table_new_full (g_str_hash, g_str_equal, NULL, g_object_unref);
  g_hash_table_insert (contacts, "", unknown);
  g_hash_table_insert (contacts, "101", known);
  g_hash_table_insert (contacts, "202", other);
  g_object_set_data (known, "individual", known);
  change (known, "name", "Contact");
  change (known, "favourite", "yes");
  set_call_data (ui, g_object_ref (call));
  g_signal_connect (ui, "notify", G_CALLBACK (observe), NULL);
  check_party (ui, NULL, NULL, FALSE);
  change (call, "id", "101");
#ifdef OLD
  check_events (0, 0, 0, 0);
  check_party (ui, "101", NULL, FALSE);
  g_assert_true (ui->best_match == unknown);
  change (call, "name", "Network");
  check_events (0, 0, 0, 0);
  g_print ("Reproduced missing number and name notifications and stale contact lookup\n");
#else
  check_events (1, 1, 1, 1);
  check_party (ui, "101", "Contact", TRUE);
  change (call, "name", "Network");
  check_events (0, 1, 0, 0);
  check_party (ui, "101", "Contact", TRUE);
  change (known, "name", "Renamed");
  g_object_notify (known, "avatar");
  change (known, "favourite", NULL);
  check_events (0, 1, 1, 1);
  check_party (ui, "101", "Renamed", FALSE);
  change (call, "id", "202");
  check_events (1, 1, 1, 1);
  check_party (ui, "202", "Network", FALSE);
  change (known, "name", "Stale");
  g_object_notify (known, "avatar");
  g_object_notify (known, "has-individual");
  change (known, "favourite", "yes");
  check_events (0, 0, 0, 0);
  change (call, "name", NULL);
  check_events (0, 1, 0, 0);
  change (call, "id", NULL);
  check_party (ui, NULL, NULL, FALSE);
  change (call, "id", "");
  g_object_notify (unknown, "avatar");
  check_events (2, 2, 3, 2);
  change (call, "id", "101");
  check_events (1, 1, 1, 1);
  check_party (ui, "101", "Stale", TRUE);
  calls_ui_call_data_mark_removed (ui);
  guint before = lookups;
  change (call, "id", "202");
  change (call, "name", "Late");
  change (known, "name", "Late");
  g_object_notify (known, "avatar");
  change (known, "favourite", NULL);
  check_events (0, 0, 0, 0);
  g_assert_cmpuint (lookups, ==, before);
  check_party (ui, "101", "Stale", TRUE);
#endif
  g_object_unref (ui);
  g_assert_null (remaining[4]);
  change (call, "id", NULL);
  change (known, "name", NULL);
  g_object_unref (call);
  g_hash_table_unref (contacts);
  for (int i = 0; i < G_N_ELEMENTS (remaining); i++)
    g_assert_null (remaining[i]);
#ifndef OLD
  g_print ("PASS late ID, network name, contact priority, replacement, withheld, stale updates and release\n");
#endif
  return 0;
}
C
flags=(-DOLD)
for tree in "$1" "$2"; do
  ui=$tree/src/calls-ui-call-data.c
  sed -n '/^struct _CallsUiCallData {/,/^};/p' "$ui" >"$tmp/struct.inc"
  awk '
    /^(calls_ui_call_data_(get_display_name|get_id|get_favourite|dispose|mark_removed)|on_notify_(name|avatar|encrypted|favourite|id)|set_call_data) \(/ {
      print previous
      copy=1
    }
    copy
    /^}/ {copy=0}
    {previous=$0}
  ' "$ui" >"$tmp/methods.inc"
  ${CC:-cc} -Wall -Werror -O1 "${flags[@]}" "$tmp/probe.c" \
      $(pkg-config --cflags --libs gio-2.0) -o "$tmp/probe"
  G_DEBUG=fatal-warnings ${RUN:-} "$tmp/probe"
  flags=()
done
