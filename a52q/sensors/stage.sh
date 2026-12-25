#!/bin/bash
# Add the ARM64 sensor proxy to a fresh copy of the A52 profile.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
usr=${1:?pass the prepared device-a52q profile}/mkosi.extra/usr
out=${2:?pass the output directory from sensors/build.sh}
(
    cd "$out"
    grep -Ex '[0-9a-f]{64}  iio-sensor-proxy' SHA256SUMS | sha256sum --strict -c -
    readelf -h iio-sensor-proxy | grep 'Machine:.*AArch64'
    readelf -d iio-sensor-proxy | grep 'NEEDED.*libssc.so.2'
)
conf=lib/systemd/system/iio-sensor-proxy.service.d/10-after-hexagonrpcd.conf
rules=lib/udev/rules.d/90-a52q-ssc-sensors.rules
hotplug=lib/bengalos-a52q/ssc-hotplug.sh
for f in "$conf" "$rules" "$hotplug"; do
    cmp "$here/../device-a52q/mkosi.extra/usr/$f" "$usr/$f"
done
test ! -e "$usr/libexec/iio-sensor-proxy-a52q"
install -Dm755 "$out/iio-sensor-proxy" "$usr/libexec/iio-sensor-proxy-a52q"
install -m644 "$here/${conf##*/}" "$usr/$conf"
install -m644 "$here/${rules##*/}" "$usr/$rules"
rm -- "$usr/$hotplug"
