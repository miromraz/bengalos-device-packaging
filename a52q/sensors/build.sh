#!/bin/bash
# Cross-build a separate sensor proxy. Leave the Debian executable intact.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
repo=$(realpath "${1:?pass the upstream iio-sensor-proxy repository}")
out=$(realpath -m "${2:?pass a new output directory}")
base=0085ddf8ecb173a1c5fcf2344aa40e561125354f
# Jan-Michael Brummer, !415. Complete discovery before advertising the bus name.
discover=a0d7a3568140ec418c89de2ea01090d114b8edd6
# Michael McAllister, !418. Announce availability even before the first claim.
announce=6f2b37f621f000b3565605b31e2d69767bdf3f6a
mkdir "$out"
cd "$out"
mkdir source
git -C "$repo" archive "$base" | tar -xf - -C source
for change in "$discover" "$announce"; do
    git -C "$repo" diff "$change^" "$change" | (cd source && git apply -)
done
(cd source && git apply "$here/input-proximity.patch")
# Verify the three changes, including the discovery regression test.
sha256sum --strict -c - <<'HASH'
069288919eab44828aff93aa3a2cced165ffed1d9a6ca2b002dc8274de5f3ed6  source/src/iio-sensor-proxy.c
f640d263de99f03c0573e49cef935e196a7828cdfc86d9fd2e862f93dfbc7514  source/tests/integration-test.py
18f4fc75aee1e6b8c2e7fae1c39551c22289bd0dcd1e86d4ffcd06f05c4c6267  source/src/drv-input-proximity.c
HASH
meson setup arm64 source --cross-file "$here/arm64.ini" --prefix=/usr \
    -Dssc-support=enabled -Dudevrulesdir=/usr/lib/udev/rules.d \
    -Dsystemdsystemunitdir=/usr/lib/systemd/system \
    -Dc_args='-O2 -fstack-protector-strong -D_FORTIFY_SOURCE=3' \
    -Dc_link_args='-Wl,-z,relro,-z,now' -Db_pie=true
meson compile -C arm64 -j2 iio-sensor-proxy
aarch64-linux-gnu-strip -o iio-sensor-proxy arm64/src/iio-sensor-proxy
readelf -h iio-sensor-proxy | grep 'Machine:.*AArch64'
readelf -d iio-sensor-proxy | grep 'NEEDED.*libssc.so.2'
sha256sum iio-sensor-proxy > SHA256SUMS
cat SHA256SUMS
