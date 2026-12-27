#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-only
# Prepare from public Git objects only. Never copy a checkout or fetch a ref.
set -euo pipefail
here=$(cd -- "$(dirname -- "$0")" && pwd)
repo=$(realpath -- "${1:?pass the upstream iio-sensor-proxy repository}")
base=0085ddf8ecb173a1c5fcf2344aa40e561125354f
discover=a0d7a3568140ec418c89de2ea01090d114b8edd6
announce=6f2b37f621f000b3565605b31e2d69767bdf3f6a
pkg=iio-sensor-proxy-a52q
tree=$pkg-3.9
export GIT_NO_REPLACE_OBJECTS=1 GIT_NO_LAZY_FETCH=1
if [[ ${2-} == --check ]]; then
    out=$(mktemp -d)
    trap 'rm -rf -- "$out"' EXIT
    contact='Recipe Fixture <fixture@example.invalid>'
else
    out=$(realpath -m -- "${2:?pass a new output directory or --check}")
    contact=${3:?pass an approved public maintainer as Name <email>}
    mkdir -- "$out"
fi
[[ $contact =~ ^[^\<\>[:cntrl:]]+\ \<[^[:space:]\<\>]+@[^[:space:]\<\>]+\>$ ]]
cd "$out"
git -C "$repo" archive --format=tar --prefix="$tree/" "$base" | tar -xf -
cd "$tree"
mkdir -p debian/{source,patches}
for file in rules copyright patched.sha256 source/format; do
    cp -- "$here/debian/$file" "debian/$file"
done
for file in control changelog; do
    CONTACT="$contact" perl -pe 's/\@CONTACT\@/$ENV{CONTACT}/g' \
        "$here/debian/$file.in" > "debian/$file"
done
make_patch() {
    local commit=$1 mr=$2 author=$3 title=$4 file=$5
    {
        printf 'Description: %s\nAuthor: %s\n' "$title" "$author"
        printf 'Origin: https://gitlab.freedesktop.org/hadess/iio-sensor-proxy/-/commit/%s\n' "$commit"
        printf 'Forwarded: https://gitlab.freedesktop.org/hadess/iio-sensor-proxy/-/merge_requests/%s\n\n' "$mr"
        git -C "$repo" diff --no-ext-diff --no-textconv --no-color --src-prefix=a/ --dst-prefix=b/ \
            "$commit^" "$commit" -- src/iio-sensor-proxy.c tests/integration-test.py
    } > "debian/patches/$file"
    echo "$file" >> debian/patches/series
}
make_patch "$discover" 415 'Jan-Michael Brummer' 'Discover sensors before D-Bus publication' 415-discovery.patch
make_patch "$announce" 418 'Michael McAllister' 'Announce availability to waiting clients' 418-availability.patch

cp "$here/../sensors/input-proximity.patch" debian/patches/
echo input-proximity.patch >> debian/patches/series
dpkg-source --before-build .
sha256sum --strict -c debian/patched.sha256
test "$(dpkg-parsechangelog -S Source)" = "$pkg"
test "$(dpkg-parsechangelog -S Version)" = 3.9-1+a52q1
test "$(dpkg-parsechangelog -S Maintainer)" = "$contact"
grep -Fxq "Maintainer: $contact" debian/control
dpkg-source --after-build .
if [[ $2 != --check ]]; then
    git -C "$repo" archive --format=tar --prefix="$tree/" "$base" | xz -T1 > "../${pkg}_3.9.orig.tar.xz"
fi
