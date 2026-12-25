#!/bin/sh
# Keep the phone reachable over the debug USB gadget net while a host is
# connected. gsd-power has sleep-inactive-{ac,battery}-type=suspend with a
# 900 s idle timeout, and SSH traffic is not activity, so the phone s2idle-
# suspends mid-session and only wakes on the power button (the USB NIC vanishes
# on the host until then). Hold a sleep+idle inhibitor whenever the gadget's UDC
# is "configured" (a host has enumerated it), and drop it when no host is
# attached so ordinary battery idle-suspend still works. A dumb wall charger
# never configures the gadget, so it does not block sleep.
#
# ponytail: 15 s state poll, not a udev rule -- a cable connect/disconnect only
#   flips the UDC state (no reliable uevent), and udev SYSTEMD_WANTS cannot stop
#   a unit on disconnect. 15 s granularity is irrelevant against the 900 s idle
#   timeout. Switch to an event source only if a faster gate is ever needed.
set -u

INH=""

drop() { [ -n "$INH" ] && kill "$INH" 2>/dev/null; INH=""; }
configured() { grep -qxs configured /sys/class/udc/*/state; }

trap 'drop; exit 0' TERM INT
trap drop EXIT

while :; do
	if configured; then
		if [ -z "$INH" ] || ! kill -0 "$INH" 2>/dev/null; then
			systemd-inhibit --what=sleep:idle --mode=block \
				--who="a52q-usbnet" --why="USB host connected" \
				sleep infinity &
			INH=$!
		fi
	else
		drop
	fi
	sleep 15
done
