#!/bin/sh
# Samsung keeps the factory BT/WiFi addresses in the EFS partition (ext4). Without them
# hci0 uses the WCN3988 ROM default AD:5A:00:00:00:22 (same on every phone) and ath10k
# picks a random MAC each boot. Mount EFS read-only just long enough to read one.
#   efs-addr.sh wifi  - before NetworkManager: tell NM to use the factory MAC on wld0
#                       (ath10k refuses a MAC change while up, so let NM set it itself)
#   efs-addr.sh bt    - once hci0 exists
set -u
efs_read() {
  M=$(mktemp -d) || return 1
  mount -o ro,noload /dev/disk/by-partlabel/efs "$M" || { rmdir "$M"; return 1; }
  head -c 17 "$M/$1" 2>/dev/null
  umount "$M"; rmdir "$M"
}

# btmgmt hangs without a tty (systemd gives it /dev/null), so run it on a pty.
pty() { timeout 8 python3 -c 'import pty,sys; pty.spawn(sys.argv[1:])' "$@"; }

case "${1:-}" in
wifi)
  A=$(efs_read wifi/.mac.info) && [ -n "$A" ] || exit 0
  mkdir -p /run/NetworkManager/conf.d
  printf '[connection-a52q-wld0]\nmatch-device=interface-name:wld0\nwifi.cloned-mac-address=%s\n' "$A" \
    > /run/NetworkManager/conf.d/50-a52q-wifi-mac.conf
  ;;
bt)
  A=$(efs_read bluetooth/bt_addr) && [ -n "$A" ] || exit 0
  # The kernel accepts a public address only while the controller is off, and
  # re-applies it on every later power-up. Changing it while bluetoothd is still
  # bringing hci0 up leaves the controller on its ROM address (AD:5A:00:00:00:22)
  # with the mgmt index stuck, so wait until bluetoothd has powered it first.
  for i in $(seq 1 60); do
    pty btmgmt --index 0 info | grep -q "current settings: powered" && break
    sleep 1
  done
  sleep 3
  for i in $(seq 1 30); do
    R=$(pty btmgmt --index 0 public-addr "$A")
    case "$R" in
      *complete*) break ;;
      *Rejected*) pty btmgmt --index 0 power off >/dev/null ;;
    esac
    sleep 2
  done
  pty btmgmt --index 0 power on >/dev/null
  ;;
esac
exit 0
