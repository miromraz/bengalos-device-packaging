#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Use the pristine 2.8.2 tarball from the Debian source package.
set -euo pipefail
here=$(cd -- "$(dirname -- "$0")" && pwd)
tarball=${1:?pass geoclue-2.0_2.8.2.orig.tar.bz2}
out=${2:?pass a new output directory}
digest=d4d65933b704d4c8d4ca9747dc511b883e35099abe534c8560f2aab3017e4cd4
test "$(sha256sum <"$tarball" | cut -d' ' -f1)" = "$digest"
mkdir -- "$out"
tar --no-same-owner --strip-components=1 -C "$out" -xjf "$tarball"
patch --batch -p1 --fuzz=0 -d "$out" <"$here/gclue-init.patch"
cd -- "$out"
echo '95892b439957539c1b5afa7e10daa04d7f490f01a05dd8d87968d6f79da1261d  libgeoclue/gclue-simple.c' |sha256sum --quiet -c -
# The fixture builds only the client. Avoid msgfmt for unused desktop files.
sed -i "/^subdir('demo')$/d; /^subdir('po')$/d" meson.build
