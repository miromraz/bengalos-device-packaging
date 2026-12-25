#!/bin/bash
# Add the A52 profile to a fresh BengalOS recipe checkout. No keys or firmware are copied.
set -euo pipefail
here=$(cd -- "$(dirname -- "$0")" && pwd)
cd "${1:?pass a fresh bengalos-recipes checkout}"
base=eda3d79ff05b0c571eb26bbfe5ab7f71d77bf13a
test "$(git rev-parse HEAD)" = "$base"
test -z "$(git status --porcelain --untracked-files=normal)"
profile=mkosi.conf.d/mkosi.profiles/device-a52q
test ! -e "$profile"
git apply --check "$here/preserve-links.patch"
git apply "$here/preserve-links.patch"
cp -a "$here/device-a52q" "$profile"
echo "Prepared the A52 profile on $base. Private hardware inputs and an exact kernel package are still required."
