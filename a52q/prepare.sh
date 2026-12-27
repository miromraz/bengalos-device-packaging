#!/bin/bash
# Add the A52 profile to a fresh BengalOS recipe checkout. No keys or firmware are copied.
set -euo pipefail
here=$(cd -- "$(dirname -- "$0")" && pwd)
cd "${1:?pass a fresh bengalos-recipes checkout}"
base=$(git rev-parse HEAD)
case "$base" in
    629b9a214d4d50fc5e6a65f274904539688ea48a) ;; # Clean /boot in immutable images
    eda3d79ff05b0c571eb26bbfe5ab7f71d77bf13a) ;; # Existing 0.26.1225.2 spare
    *) echo "Unsupported BengalOS recipe revision: $base" >&2; exit 1 ;;
esac
test -z "$(git status --porcelain --untracked-files=normal)"
profile=mkosi.conf.d/mkosi.profiles/device-a52q
test ! -e "$profile"
git apply --check "$here/preserve-links.patch"
git apply "$here/preserve-links.patch"
cp -a "$here/device-a52q" "$profile"
# On this phone ReadOnly=1 alone left GPT bit 60 clear. Override only
# the A52's three system transfers, preserving the shared image profile.
base_defs=mkosi.conf.d/mkosi.profiles/image-immutable/mkosi.extra/usr/lib/sysupdate.d
defs=$profile/mkosi.extra/usr/lib/sysupdate.d
mkdir -p "$defs"
for transfer in 10-usr-verity-sig 11-usr-verity 12-usr; do
    src=$base_defs/$transfer.transfer
    test "$(grep -c '^PartitionFlags=' "$src")" -eq 1
    grep -Fxq 'PartitionFlags=0' "$src"
    grep -Fxq 'ReadOnly=1' "$src"
    sed 's/^PartitionFlags=0$/PartitionFlags=0x1000000000000000/' "$src" >"$defs/$transfer.transfer"
done
echo "Prepared the A52 profile on $base. Private hardware inputs and an exact kernel package are still required."
