#!/bin/bash
# Run against the GNOME Calls source before and after the two A52 patches.
set -euo pipefail
cd "$(dirname "$0")"
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
for stage in original patched; do
    if [[ $stage == original ]];then
        src=$1
    else
        src=$2
    fi
    {
        echo 'static void'
        sed -n '/^call_state_changed_cb (/,/^}/p' "$src/src/calls-call-selector-item.c"
        echo 'static void'
        sed -n '/^set_state (/,/^}/p' "$src/src/calls-ui-call-data.c"
        echo 'static gboolean'
        sed -n '/^on_delay_set_active (/,/^}/p' "$src/src/calls-ui-call-data.c"
        echo 'static void schedule (CallsUiCallData *self) {'
        sed -n '/^#define DELAY_UI_MS/p; /^  self->set_active_id = g_timeout_add/,/);$/p' "$src/src/calls-ui-call-data.c"
        echo '}'
        if [[ $stage == patched ]];then
            echo '#define PATCHED 1'
            if grep -q '^voice_mode_read (' "$src/subprojects/libcall-ui/src/cui-call-display.c"; then
                echo '#define INTERRUPTED 1'
                sed -n '/^#define CALL_AUDIO_\(BUS\|PATH\) /p' "$src/subprojects/libcall-ui/src/cui-call-display.c"
            fi
            sed -n '/^static guint voice_users;/,/^G_GNUC_END_IGNORE_DEPRECATIONS/p' \
              "$src/subprojects/libcall-ui/src/cui-call-display.c"
        fi
    } >"$tmp/methods.inc"
    # Set CC, RUN and PKG_CONFIG_LIBDIR for a cross test.
    ${CC:-cc} -Wall -Werror -O1 -I"$tmp" test-overlap.c \
        $(pkg-config --cflags --libs gio-2.0) -o "$tmp/probe"
    ${RUN:-} "$tmp/probe"
done
