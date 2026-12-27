#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Run from a configured cross-build with source/ and rel/ alongside this script.
set -euo pipefail
tmp=$(mktemp -d)
trap 'rm -f "$tmp/fixture-pulse.c" "$tmp/check";rmdir "$tmp"' EXIT
flags=()
case ${1:-candidate} in
  baseline) flags+=(-DBASELINE) ;;
  prior) ;;
  external) flags+=(-DEXTERNAL) ;;
  process) flags+=(-DEXTERNAL -DMIC_EVENTS -DRECOVERY -DPROCESS_ROUTE) ;;
  recovery) flags+=(-DEXTERNAL -DMIC_EVENTS -DRECOVERY) ;;
  candidate) flags+=(-DEXTERNAL -DMIC_EVENTS) ;;
  *) exit 2 ;;
esac
sed -E 's/^(CadPulse \*|void )(cad_pulse_get_default|cad_pulse_mute_mic|cad_pulse_enable_speaker)\(/\1unused_\2(/' \
    source/src/cad-pulse.c >"$tmp/fixture-pulse.c"
aarch64-linux-gnu-gcc -O2 -ffunction-sections -fdata-sections -Wall "${flags[@]}" \
    -I"$tmp" -Irel -Isource/src -Isource/libcallaudio -Irel/libcallaudio \
    -Irel/data -Irel/src -Isource -Isource/data \
    $(pkg-config --cflags alsa libpulse libpulse-mainloop-glib appstream gio-unix-2.0) \
    test-transitions.c -Wl,--gc-sections $(pkg-config --libs gio-unix-2.0) -o "$tmp/check"
qemu-aarch64 -L /usr/aarch64-linux-gnu -E LD_LIBRARY_PATH=/usr/lib/aarch64-linux-gnu "$tmp/check"
