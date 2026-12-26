"""Measure the first sensor reply and later announcements on A52 startup or daemon restart."""
from pathlib import Path
import subprocess
import sys
import time

from gi.repository import Gio, GLib

observe = sys.argv[1:] == ['--observe-boot']
if (not __debug__ or (not observe and sys.argv[1:] != ['--restart-proxy'])
        or Path('/proc/device-tree/model').read_bytes() != b'Samsung Galaxy A52\0'):
    raise SystemExit('Run only on the A52 with --observe-boot or --restart-proxy under the phone lock')

bus = Gio.bus_get_sync(Gio.BusType.SYSTEM)
iface = 'net.hadess.SensorProxy'
path = '/net/hadess/SensorProxy'
props = 'org.freedesktop.DBus.Properties'
dbus = 'org.freedesktop.DBus'
expected = {'HasAccelerometer', 'HasProximity', 'HasAmbientLight', 'HasCompass'}
announced = set()
unexpected = set()
initial = set()
owner = None
failures = []
start = time.monotonic()


def elapsed():
    return round(time.monotonic() - start, 3)


def properties(suffix=''):
    (values,) = bus.call_sync(owner, path + suffix, props, 'GetAll',
                              GLib.Variant('(s)', (iface + suffix.replace('/', '.'),)),
                              GLib.VariantType.new('(a{sv})'), Gio.DBusCallFlags.NONE, 8000, None).unpack()
    return values


def changed(conn, sender, obj, interface, signal, args):
    if sender != owner:
        return
    _, values, _ = args.unpack()
    announced.update(k for k, v in values.items() if k in expected and v)
    unexpected.update(values.keys() - expected)


def acquired(conn, sender, obj, interface, signal, args):
    global owner
    _, _, new = args.unpack()
    if not new:
        return
    if owner:
        failures.append('Second startup')
        return
    owner = new
    try:
        values = properties() | properties('/Compass')
        initial.update(k for k in expected if values[k])
        print('First reply', elapsed(), sorted(initial), flush=True)
    except Exception as exc:
        failures.append(str(exc))


bus.signal_subscribe(None, props, 'PropertiesChanged', None, None, Gio.DBusSignalFlags.NONE, changed)
bus.signal_subscribe(dbus, dbus, 'NameOwnerChanged', '/org/freedesktop/DBus', iface,
                     Gio.DBusSignalFlags.NONE, acquired)
# Flush AddMatch calls before starting the service job.
bus.call_sync(dbus, '/org/freedesktop/DBus', dbus, 'GetId', None, None,
              Gio.DBusCallFlags.NONE, 3000, None)
if observe:
    # Wait for the desktop to request the service. No activation or restart.
    if bus.call_sync(dbus, '/org/freedesktop/DBus', dbus, 'NameHasOwner',
                     GLib.Variant('(s)', (iface,)), GLib.VariantType.new('(b)'),
                     Gio.DBusCallFlags.NONE, 3000, None).unpack()[0]:
        raise SystemExit('Sensor service already running')
    job = None
    print('Waiting for first sensor owner', flush=True)
else:
    job = subprocess.Popen(['systemctl', 'restart', 'iio-sensor-proxy.service'])
context = GLib.MainContext.default()


def pump():
    while context.pending():
        context.iteration(False)
    time.sleep(0.01)


while ((job and job.poll() is None) or not owner) and elapsed() < 35:
    pump()
assert (not job or job.poll() == 0) and owner and not failures, failures
end = elapsed() + 0.6
while elapsed() < end:
    pump()
final = properties() | properties('/Compass')
print('Settled', elapsed(), sorted(k for k in expected if final[k]))
if observe:
    # Phosh may already have claimed a sensor. Do not log readings.
    assert not failures and initial == expected and all(final[k] for k in expected), failures
    print('PASS first query and settled capabilities at boot')
    raise SystemExit(0)
print('Unclaimed announcements', sorted(announced), 'unexpected properties', sorted(unexpected))
assert initial == expected and announced == expected and not unexpected
assert all(final[k] for k in expected)

# Claim from this connection only after observing the unclaimed client.
def call(method):
    bus.call_sync(owner, path, iface, method, None, None, Gio.DBusCallFlags.NONE, 5000, None)


call('ClaimAccelerometer')
try:
    end = elapsed() + 6
    while elapsed() < end:
        values = properties()
        orientation, tilt = values['AccelerometerOrientation'], values['AccelerometerTilt']
        if (orientation, tilt) != ('undefined', 'undefined'):
            break
        time.sleep(0.1)
    print('Claim result', elapsed(), orientation, tilt)
    assert (orientation, tilt) != ('undefined', 'undefined')
finally:
    call('ReleaseAccelerometer')
print('PASS first query, unclaimed availability, claimed acceleration')
