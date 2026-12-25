#!/bin/sh
# WORKAROUND for iio-sensor-proxy 3.9 (upstream issue 437, open): the daemon owns its
# bus name before it has found its sensors, and the SSC drivers spin the main loop
# while they probe, so a ClaimLight sent the moment the name appears (gsd-power does
# that) is recorded but never starts the sensor. Only the hotplug path replays earlier
# claims. So start the daemon with just the compass discoverable ("change" event, see
# 90-a52q-ssc-sensors.rules), then announce light and accelerometer with "add" events.
# Drop this once the daemon replays startup claims itself.
trigger() {
  timeout 10 udevadm trigger --settle --action="$1" --subsystem-match=misc --sysname-match='fastrpc-adsp*'
}
# Set when the hotplug start did not work (no SSC compass to start on, discovery stuck,
# light or accelerometer missing afterwards): from then on probe everything at startup
# as before (the race is back, but there are sensors). At most one restart per boot.
OLD=/run/a52q-ssc-old-startup
P=/net/hadess/SensorProxy
I=net.hadess.SensorProxy

now() { cut -d. -f1 /proc/uptime; }

# wait_true SECONDS OBJECT INTERFACE PROPERTY: poll a boolean property of the daemon.
# Gives up when the time is over or the daemon has left the bus; a single query may
# hang while the daemon is busy, so each one is cut off as well.
wait_true() {
  END=$(($(now) + $1))
  until H=$(timeout 2 busctl --system get-property $I "$2" "$3" "$4" 2>/dev/null)
        [ "$H" = "b true" ]; do
    [ "$(now)" -lt "$END" ] || return 1
    [ -n "$H" ] || timeout 2 busctl --system status $I >/dev/null 2>&1 || return 1
    sleep 0.1
  done
}

old_startup() {
  echo "ssc-hotplug: $1, restarting iio-sensor-proxy with the old startup"
  # The flag first: without it the restarted unit would end up here again.
  : > $OLD || exit 0
  exec systemctl --no-block restart iio-sensor-proxy.service
}

case "$1" in
pre)
  if [ -e $OLD ]; then trigger add || trigger add; else trigger change; fi
  ;;
post)
  [ -e $OLD ] && exit 0
  # HasCompass turns true once startup discovery is over and the daemon listens for
  # uevents; an "add" sent earlier would be dropped. Compass is the last sensor type
  # the startup code opens, which makes a hotplug during that open safe.
  wait_true 15 $P/Compass $I.Compass HasCompass || old_startup "no SSC compass to start on"
  # The daemon takes one new sensor type per "add" event and handles them one at a
  # time: light first, then the accelerometer.
  trigger add
  trigger add
  wait_true 5 $P $I HasAmbientLight && wait_true 5 $P $I HasAccelerometer ||
    old_startup "light or accelerometer did not appear"
  ;;
esac
