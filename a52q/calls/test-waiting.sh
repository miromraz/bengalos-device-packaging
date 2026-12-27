#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Pass the patched Calls source root. Exercise dispatch and completion only.
set -euo pipefail
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
source_file=$1/plugins/provider/mm/calls-mm-origin.c
if grep -q 'mm_modem_voice_call_waiting_setup\|mm_modem_voice_call_waiting_query' "$source_file";then
    echo "Unexpected network setting operation" >&2
    exit 1
fi
awk '/^(answer_ready|calls_mm_origin_answer) \(/ { print previous; emit=1 }
     emit
     /^}/ {emit=0}
     {previous=$0}' "$source_file" >"$tmp/dispatch.inc"
${CC:-cc} -Wall -Werror -O1 -I"$tmp" "$(dirname "$0")/test-waiting.c" \
    $(pkg-config --cflags --libs gio-2.0) -o "$tmp/probe"
G_DEBUG=fatal-warnings ${RUN:-} "$tmp/probe"
