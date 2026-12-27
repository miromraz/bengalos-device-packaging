#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Offline. Use the source profile or pass the directory produced by prepare.sh.
set -euo pipefail
here=$(cd -- "$(dirname -- "$0")" && pwd)
profile=${1:-"$here/../device-a52q"}
src=$profile/mkosi.extra
lib=$src/usr/lib/bengalos-a52q
sys=$src/usr/lib/systemd
preset=$sys/system-preset/10-bengalos-a52q.preset
units=(a52q-gnss.socket a52q-gnss.service a52q-gnss-assist.timer a52q-gnss-assist.service)

packages=$(awk '/^Packages=/ {p=1; next} /^[^[:space:]]/ {p=0} p {print $1}' "$profile/mkosi.conf")
for pkg in python3 python3-gi gir1.2-qmi-1.0 gir1.2-qrtr-1.0 geoclue-2.0 gnome-maps \
           libqmi-utils qrtr-tools ca-certificates tzdata; do
    grep -Fxq "$pkg" <<<"$packages" ||
        { echo "Missing GNSS dependency $pkg" >&2; exit 1; }
done
for f in gnss-assist.py loc-follow.py; do
    test -x "$lib/$f"
    grep -Fxq '# SPDX-License-Identifier: GPL-3.0-or-later' "$lib/$f"
done
python3 -B "$lib/gnss-assist.py" selftest
python3 -B "$here/test_fixgate.py" "$lib/loc-follow.py"

# The stock demo agent also registers with GeoClue and ignores Location.
mask=$src/etc/xdg/autostart/geoclue-demo-agent.desktop
python3 -B - "$mask" <<'PY'
import configparser
import sys
entry = configparser.ConfigParser(interpolation=None)
entry.optionxform = str
with open(sys.argv[1]) as f:
    entry.read_file(f)
desktop = entry['Desktop Entry']
if desktop.get('Type') != 'Application' or desktop.get('Hidden') != 'true':
    raise SystemExit('GeoClue demo agent must be masked on Phosh')
PY

grep -Fxq 'enable a52q-gnss.socket' "$preset"
grep -Fxq 'enable a52q-gnss-assist.timer' "$preset"
grep -Fxq 'SocketGroup=geoclue' "$sys/system/a52q-gnss.socket"
grep -Fxq 'SocketMode=0660' "$sys/system/a52q-gnss.socket"
grep -Fxq 'ListenStream=/run/gps-share.sock' "$sys/system/a52q-gnss.socket"
grep -Fxq 'nmea-socket=/run/gps-share.sock' "$src/etc/geoclue/conf.d/90-a52q-gnss.conf"
grep -Fxq 'enable=false' "$src/etc/geoclue/conf.d/91-a52q-gnss-no-modem-gps.conf"
grep -Fxq 'ExecStartPre=-/usr/lib/bengalos-a52q/gnss-assist.py start' \
    "$sys/system/a52q-gnss.service.d/10-a52q-gnss-assist.conf"
grep -Fxq 'ExecStart=/usr/lib/bengalos-a52q/gnss-assist.py fetch' "$sys/system/a52q-gnss-assist.service"
grep -Fxq 'OnBootSec=2min' "$sys/system/a52q-gnss-assist.timer"
grep -Fxq 'OnUnitActiveSec=12h' "$sys/system/a52q-gnss-assist.timer"

# Only the GNSS units are real here. Supply minimal targets so systemd can
# check dependency ordering without the rest of the distribution or a boot.
root=$(mktemp -d)
trap 'rm -rf -- "${root:?}"' EXIT
dir=$root/usr/lib/systemd/system
mkdir -p "$dir" "$dir-preset" "$root/usr/lib/bengalos-a52q" "$root/etc/systemd/system"
cp "$lib"/{loc-follow,gnss-assist}.py "$root/usr/lib/bengalos-a52q/"
cp "$preset" "$dir-preset/"
cp -r "$sys"/system/a52q-gnss* "$dir/"
for target in sysinit basic sockets timers network-online shutdown; do
    printf '[Unit]\nDescription=Test %s\n' "$target" > "$dir/$target.target"
done
systemd-analyze --root="$root" --recursive-errors=yes verify "${units[@]}"
systemctl --root="$root" preset a52q-gnss.socket a52q-gnss-assist.timer
for unit in a52q-gnss.socket a52q-gnss-assist.timer; do
    test "$(systemctl --root="$root" is-enabled "$unit")" = enabled
done
echo 'PASS GNSS profile, fix filter, assistance, units and presets'
