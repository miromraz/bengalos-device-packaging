#!/bin/sh
# Give the A52 debug-usbnet gadget a fixed, unique host-side MAC.
#
# This phone and the Pixel 4a both run the shared debug-usbnet gadget, both answer
# 172.16.42.1 and otherwise get kernel-random MACs. The unit drop-in gives the A52
# its own product/serial strings; the pinned locally-administered MAC below is what
# the host's a52-netns matcher keys on, so it picks THIS phone and only this phone.

# Runs as ExecStartPre of bengalos-debug-usbnet.service, i.e. before that unit
# binds the gadget, so host_addr (writable only while unbound) sticks and the
# main script binds with it. Never fails the unit.
set -u

G=/sys/kernel/config/usb_gadget/bengalos-debug
MAC=02:a5:2c:00:00:01

[ -d /sys/kernel/config/usb_gadget ] || modprobe libcomposite 2>/dev/null || true
[ -d /sys/kernel/config/usb_gadget ] || exit 0

mkdir -p "$G/functions/ecm.usb0"
# host_addr is only writable while the gadget is not bound to a UDC; the main
# ExecStart rebinds immediately after us, so a stray unbind here is harmless.
[ -s "$G/UDC" ] && echo "" > "$G/UDC" 2>/dev/null
echo "$MAC" > "$G/functions/ecm.usb0/host_addr" 2>/dev/null || true
exit 0
