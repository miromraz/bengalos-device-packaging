#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
set -euo pipefail
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
base=$(dirname "$0")
flags=(-DOLD)
for tree in "$1" "$2";do
  src=$tree/src
  ui=$src/calls-ui-call-data.c
  {
    echo 'static void'
    sed -n '/^set_state (/,/^}/p' "$ui"
    echo 'static void'
    sed -n '/^on_notify_state (/,/^}/p' "$ui"
    awk '/^calls_ui_call_data_(was_declined|mark_removed) \(/ {print "gboolean";p=1} p; /^}/ {p=0}' "$ui"
    echo 'static gboolean'
    sed -n '/^on_delay_set_active (/,/^}/p' "$ui"
    echo 'static void schedule (CallsUiCallData *self) {'
    sed -n '/^#define DELAY_UI_MS/p; /^  self->set_active_id = g_timeout_add/,/);$/p' "$ui"
    echo '}'
    sed -n '/^struct CallsRemoveData {/,/^#undef DELAY_CALL_REMOVE_MS/p' "$src/calls-manager.c" |
      sed -e 's/DELAY_CALL_REMOVE_MS 3000/DELAY_CALL_REMOVE_MS 225/'
    echo 'static void'
    sed -n '/^state_changed_cb (/,/^}/p' "$src/calls-notifier.c"
    echo 'static void export_call (CallsDBusManager *self, GObject *call) {'
    echo 'g_autoptr (GObject) object = g_object_new (G_TYPE_OBJECT, NULL);'
    sed -n '/^  g_object_set_data_full (G_OBJECT (object), "call"/p; /^  g_list_store_append (self->objs/p' "$src/calls-dbus-manager.c"
    echo '}'
    echo 'static void get_time (CallsUiCallData *self, GValue *value) {switch (PROP_ACTIVE_TIME) {'
    sed -n '/^  case PROP_ACTIVE_TIME:/,/^  case PROP_UI_ACTIVE:/{ /PROP_UI_ACTIVE/d; p; }' "$ui"
    echo '}}'
  } >"$tmp/methods.inc"
  ${CC:-cc} -Wall -Werror -O1 "${flags[@]}" -I"$tmp" "$base/test-end.c" \
      $(pkg-config --cflags --libs gio-2.0) -o "$tmp/probe"
  ${RUN:-} "$tmp/probe"
  flags=()
done
