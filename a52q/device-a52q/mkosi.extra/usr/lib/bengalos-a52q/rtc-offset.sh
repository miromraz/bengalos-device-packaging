#!/bin/sh
# The pm6150 RTC keeps counting but is read-only to Linux (TZ owns it; RTC_SET_TIME
# fails), and it counts from an arbitrary epoch. Like Android's time_daemon, keep the
# offset between real time and the RTC in a file: save it at shutdown, add it back at
# boot. NTP corrects any drift once a network is up.
RTC=/sys/class/rtc/rtc0/since_epoch
F=/var/lib/bengalos-a52q/rtc-offset
case "$1" in
restore)
  [ -r "$F" ] && [ -r "$RTC" ] || exit 0
  T=$(( $(cat $RTC) + $(cat $F) ))
  # never step the clock backwards
  if [ "$T" -gt "$(date +%s)" ]; then date -u -s "@$T" >/dev/null; fi
  ;;
save)
  NOW=$(date +%s)
  # 2025-01-01: only save a clock that has been set (NTP or by hand)
  [ "$NOW" -gt 1735689600 ] || exit 0
  mkdir -p "${F%/*}"
  echo $(( NOW - $(cat $RTC) )) > "$F"
  ;;
esac
