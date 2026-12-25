#!/bin/sh
# Runs a52q-wifi-recover against fake tools. Prints ok or the difference.
here=$(cd "$(dirname "$0")" && pwd); t=$(mktemp -d); trap 'rm -rf "$t"' EXIT
cat > $t/sleep <<'S'
#!/bin/sh
# the 2 s and 15 s pauses are inside an attempt; every other call is one round of the loop
echo "sleep $1" >> $T/log
[ $1 = 2 ] || [ $1 = 15 ] || { n=$(($(cat $T/n) + 1)); echo $n > $T/n; [ $n -le $ROUNDS ]; }
S
cat > $t/nmcli <<'S'
#!/bin/sh
case "$*" in 'radio wifi') echo "${RADIO-enabled}" ;;
*GENERAL.STATE*) echo "${STATE-30} (state)" ;;
*list*) [ -z "$LIST_FAILED" ] || exit 1; if [ $(cat $T/n) -lt $DEAF ]; then echo AA; fi ;; *) echo "nmcli $*" >> $T/log ;; esac
S
cat > $t/iw <<'S'
#!/bin/sh
[ $(cat $T/n) -lt $HEALED ] || echo 'BSS aa'
S
printf '#!/bin/sh\necho "ip $*" >> $T/log\n' > $t/ip
printf '#!/bin/sh\n[ $1 = show ] && echo "Powered: yes" || echo "bt $*" >> $T/log\n' > $t/bluetoothctl
chmod +x $t/*; export T=$t PATH=$t:$PATH
run() { echo 0 > $t/n; : > $t/log; ROUNDS=$1 DEAF=$2 HEALED=$3 sh $here/../device-a52q/mkosi.extra/usr/lib/bengalos-a52q/a52q-wifi-recover lo > $t/out; }
fail() { echo "FAIL $1"; cat $t/log $t/out; exit 1; }
export ROUNDS DEAF HEALED
run 20 99 99; [ ! -s $t/out ] && ! grep -q ip $t/log || fail 'touches a radio that works'
run 4 2 99; [ "$(grep -c 'ip link set lo down' $t/log)" = 1 ] && ! grep -q bt $t/log || fail 'one restart after three empty rounds'
run 6 2 99; [ "$(grep -c 'ip link set lo down' $t/log)" = 2 ] && ! grep -q bt $t/log || fail 'backoff without touching Bluetooth'
run 6 2 5; [ "$(grep -c 'ip link set lo down' $t/log)" = 1 ] || fail 'stops when a scan finds something'
for STATE in 10 20 40 70 100 110; do
	export STATE; run 6 1 99; ! grep -qv "^sleep " "$t/log" || fail "touched device in state $STATE"
done
unset STATE
RADIO=disabled run 6 1 99; ! grep -qv "^sleep " "$t/log" || fail 'Wi-Fi disabled'
LIST_FAILED=1 run 6 1 99; ! grep -qv "^sleep " "$t/log" || fail 'list failed'
echo ok
