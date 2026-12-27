#!/bin/bash
# Produce a private mkosi input from the review27 build and the two rebuilt modules.
set -euo pipefail
export SOURCE_DATE_EPOCH=1798156800
art=$(realpath "${1:?review27 artifact directory}")
mods=$(realpath "${2:?rebuilt sensor module directory}")
k=7.4.0-sm7125-a52q-review27
stage=$(mktemp -d)
trap 'rm -rf "$stage"' EXIT
(
cd "$art"
sha256sum --quiet -c SHA256SUMS
sha256sum -c - <<'HASH'
d240eea596ad9eb8a1d0ce89fe3daafd886c555bd7d6fe41880d83896bb85d79  vmlinuz.efi
d9b53019b9b3ea9e0ac043f59ccc7603c501cdcefe7e412e4450b4234c46e647  sm7125-samsung-a52q.dtb
ec414e112b3ad1d859eb1bf532e29a84dbf95c5bc0bcfe39c8ff677252182a15  modules-7.4.0-sm7125-a52q-review27.tar
d8fe7f616981c6025091e17a661aded354ae06b6aaef38a38ad8115ffddc68df  modules.sha256
73d2acb8d16ac53685dafcbdeecf12eb08903041cfedd2590cc2632c691e6e79  config-7.4.0-sm7125-a52q-review27
HASH
)
# Keep the original probe-only build reproducible alongside the gain fix.
case $(sha256sum "$mods/gc5035.ko.zst" | cut -d' ' -f1) in
    1ecd92df41dcb2a5bea51d06b5d49c22f231d78cbb28b79d8250fbaec26a25e0) revision=1 ;;
    79c55859a1943b40ec7d68529433dee1dea12ab00269047d76a80cf4c5bf30f3) revision=2 ;;
    *) echo "Unexpected GC5035 module" >&2; exit 1 ;;
esac
echo "dd71ec51b47b6209bff61747ae33a55f69356d14d52852f3abbb7faa2a4bd863  $mods/s5k3l6xx.ko.zst" |sha256sum -c -
mkdir -p "$stage"/{DEBIAN,boot,usr/lib}
tar -xf "$art/modules-$k.tar" -C "$stage/usr" --no-same-owner
m="$stage/usr/lib/modules/$k"
(cd "$m"; sha256sum --quiet -c "$art/modules.sha256")
for n in gc5035 s5k3l6xx; do
    f="$mods/$n.ko.zst"
    test "$(modinfo -F name "$f")" = "$n"
    test "$(modinfo -F intree "$f")" = Y
    test "$(modinfo -F vermagic "$f")" = "$(modinfo -F vermagic "$m/kernel/drivers/media/i2c/$n.ko.zst")"
    install -m644 "$f" "$m/kernel/drivers/media/i2c/"
done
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
Version: $k-$revision
Section: kernel
Priority: optional
Maintainer: Mobile Linux Review <mobile-linux-review@localhost>
Description: Galaxy A52 4G development kernel for the BengalOS image builder
 Private review27 build with the GC5035 and S5K3L6XX probe fix.
CONTROL
dpkg-deb --root-owner-group -Zxz -z2 --build "$stage" "linux-image-${k}_${k}-${revision}_arm64.deb"
