#!/bin/bash
# Produce a private mkosi input from the review34 build. Kernel, device tree and all modules come from one source tree.
set -euo pipefail
export SOURCE_DATE_EPOCH=1798804800
art=$(realpath "${1:?review34 artifact directory}")
k=7.4.0-sm7125-a52q-review34
stage=$(mktemp -d)
trap 'rm -rf "$stage"' EXIT
(
cd "$art"
sha256sum --quiet -c SHA256SUMS
sha256sum -c - <<'HASH'
c2b6204f3b49b9a4e7eba778a421e04a7bf1a4347bab73c0ffd82aed88e0fefe  vmlinuz.efi
242aba45eb067b9ed219baa459832229376aefe55ba9bf39cd18798cf1e77aaf  sm7125-samsung-a52q.dtb
b43165a1aadec0ab8274367cabbb0c2a705bbc46c461c6345e8bc527415a1744  modules-7.4.0-sm7125-a52q-review34.tar
897073f5dfea004796f14500ef726f079deb7a5c76bff7e2fd965fe2aa0b013a  modules.sha256
67f52f408100623c5583581955709e44961735079debdba5b6dd726019ec5cd3  config-7.4.0-sm7125-a52q-review34
HASH
)
mkdir -p "$stage"/{DEBIAN,boot,usr/lib}
tar -xf "$art/modules-$k.tar" -C "$stage/usr" --no-same-owner
m="$stage/usr/lib/modules/$k"
(cd "$m"; sha256sum --quiet -c "$art/modules.sha256")
depmod -b "$stage/usr" -e -F "$art/System.map" "$k" 2>"$stage/depmod.log"
if test -s "$stage/depmod.log"; then cat "$stage/depmod.log" >&2; exit 1; fi
rm "$stage/depmod.log"
install -m644 "$art/config-$k" "$stage/boot/"
install -m644 "$art/System.map" "$stage/boot/System.map-$k"
install -m755 "$art/vmlinuz.efi" "$stage/boot/vmlinuz-$k"
install -Dm644 "$art/sm7125-samsung-a52q.dtb" "$stage/usr/lib/linux-image-$k/qcom/sm7125-samsung-a52q.dtb"
cat >"$stage/DEBIAN/control" <<CONTROL
Package: linux-image-$k
Architecture: arm64
Version: $k-1
Section: kernel
Priority: optional
Maintainer: Mobile Linux Review <mobile-linux-review@localhost>
Description: Galaxy A52 4G development kernel for the BengalOS image builder
 Private review34 build.
CONTROL
dpkg-deb --root-owner-group -Zxz -z2 --build "$stage" "linux-image-${k}_${k}-1_arm64.deb"
