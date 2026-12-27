#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Offline comparison for Maps. No system install.
set -euo pipefail
export LC_ALL=C SOURCE_DATE_EPOCH=1782902400
src=$1
out=$2
shift 2
meson setup "$out" "$src" --prefix=/usr --buildtype=release --wrap-mode=nodownload \
    -Denable-backend=false -Ddemo-agent=false -Dgtk-doc=false -Dintrospection=false -Dvapi=false "$@"
ninja -C "$out" -j1 libgeoclue/libgeoclue-2.so.0.0.0
