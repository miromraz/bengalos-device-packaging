#!/usr/bin/python3
# SPDX-License-Identifier: GPL-3.0-only
"""Run under dbus-run-session with a native proxy and its upstream test data."""
import os
from pathlib import Path
import subprocess
import sys
import time

from gi.repository import Gio, GLib

NAME = 'net.hadess.SensorProxy'
ROOT = '/net/hadess/SensorProxy'
DBUS = 'org.freedesktop.DBus'
ADDRESS = os.environ['DBUS_SESSION_BUS_ADDRESS']


def client():
    flags = Gio.DBusConnectionFlags
    return Gio.DBusConnection.new_for_address_sync(
        ADDRESS, flags.AUTHENTICATION_CLIENT | flags.MESSAGE_BUS_CONNECTION)


def call(bus, method):
    return bus.call_sync(NAME, ROOT, NAME, method + 'Proximity', None, None,
                         Gio.DBusCallFlags.NO_AUTO_START, 2000, None)


def wait_pid(bus):
    for _ in range(100):
        try:
            return bus.call_sync(DBUS, '/org/freedesktop/DBus', DBUS, 'GetConnectionUnixProcessID',
                                 GLib.Variant('(s)', (NAME,)), None,
                                 Gio.DBusCallFlags.NO_AUTO_START, 1000, None).unpack()[0]
        except GLib.Error as exc:
            if not exc.matches(Gio.dbus_error_quark(), Gio.DBusError.NAME_HAS_NO_OWNER):
                raise
            time.sleep(.025)
    raise RuntimeError('proxy failed to start')


def exercise(binary):
    first, second = client(), client()
    with subprocess.Popen([binary], env=dict(os.environ, DBUS_SYSTEM_BUS_ADDRESS=ADDRESS)) as daemon:
        try:
            pid = wait_pid(first)
            if pid != daemon.pid:
                raise RuntimeError('unexpected bus owner')
            event = os.stat('/dev/input/event4')

            def count():
                result = 0
                for fd in Path('/proc', str(pid), 'fd').iterdir():
                    try:
                        result += os.path.samestat(event, fd.stat())
                    except FileNotFoundError:
                        continue
                return result

            def expect(stage, expected):
                for _ in range(40):
                    actual = count()
                    if actual == expected:
                        return
                    time.sleep(.01)
                raise RuntimeError(f'{stage} expected {expected} descriptors, saw {actual}')

            expect('idle', 0)
            call(first, 'Claim')
            expect('first', 1)
            call(second, 'Claim')
            call(first, 'Release')
            expect('shared', 1)
            call(second, 'Release')
            expect('last release', 0)
            call(first, 'Claim')
            expect('reopened', 1)
            first.close_sync()
            expect('lost client', 0)
            if wait_pid(second) != pid:
                raise RuntimeError('proxy changed')
            print('PASS idle, shared claim, last release, reopen and disconnect')
        finally:
            daemon.terminate()
            try:
                daemon.wait(timeout=2)
            except subprocess.TimeoutExpired:
                daemon.kill()


if __name__ == '__main__':
    if not os.environ.get('UMOCKDEV_DIR'):
        raise SystemExit('use umockdev-run with upstream input-proximity-data')
    os.environ['DBUS_SYSTEM_BUS_ADDRESS'] = ADDRESS
    from dbusmock import DBusTestCase
    server, policy = DBusTestCase.spawn_server_template('polkitd', {}, stdout=subprocess.DEVNULL)
    try:
        policy.SetAllowed(['net.hadess.SensorProxy.claim-sensor'])
        exercise(sys.argv[1])
    finally:
        server.terminate()
        server.wait(timeout=2)
