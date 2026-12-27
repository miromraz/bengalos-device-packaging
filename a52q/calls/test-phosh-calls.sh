#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Pass patched Phosh source and its Meson build directory, in that order.
set -euo pipefail
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
base=$(dirname "$0")
dbus=$2/src/dbus
{
  sed -n '/^  PHOSH_CALL_STATE_.* =/p' "$1/src/calls-manager.h"
} > "$tmp/states.inc"
{
  echo 'static void'
  sed -n '/^select_active_call (/,/^}/p' "$1/src/calls-manager.c"
  echo 'static void'
  sed -n '/^sync_call (/,/^}/p' "$1/src/calls-manager.c"
  echo 'static void'
  sed -n '/^on_call_obj_removed (/,/^}/p' "$1/src/calls-manager.c"
} > "$tmp/methods.inc"
${CC:-cc} -O1 -Wall -Werror -I"$tmp" -I"$dbus" "$base/test-phosh-calls.c" \
  "$dbus/calls-dbus.c" $(pkg-config --cflags --libs gio-unix-2.0) -o "$tmp/probe"
G_DEBUG=fatal-warnings ${RUN:-} "$tmp/probe"
