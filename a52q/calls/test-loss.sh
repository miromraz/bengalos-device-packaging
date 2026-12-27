#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Build the isolated failure injector. Run only on a private empty server.
set -euo pipefail
case $1 in before) flags=(-DBEFORE);; after) flags=();; *) exit 2;; esac
tmp=$(mktemp -d)
trap 'rm -f "$tmp/loss-pulse.c";rmdir "$tmp"' EXIT
sed -E 's/^CadPulse \*cad_pulse_get_default\(/CadPulse *unused_cad_pulse_get_default(/;s/^#include "a52-speaker.h"/#define a52_speaker(x) (abort(), FALSE)\n#define a52_speaker_active() (abort(), FALSE)/' \
    source/src/cad-pulse.c >"$tmp/loss-pulse.c"
libs=(libpulse libpulse-mainloop-glib appstream gio-unix-2.0)
aarch64-linux-gnu-gcc -O2 -ffunction-sections -fdata-sections -Wall "${flags[@]}" \
    -I"$tmp" -Irel -Isource/src -Isource/libcallaudio -Irel/libcallaudio \
    -Irel/data -Irel/src -Isource -Isource/data \
    $(pkg-config --cflags alsa "${libs[@]}") test-loss.c -Wl,--gc-sections \
    $LDFLAGS $(pkg-config --libs "${libs[@]}") -o "loss-$1"
