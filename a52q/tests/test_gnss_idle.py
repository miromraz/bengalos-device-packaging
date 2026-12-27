#!/usr/bin/python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Real GLib loop and Unix sockets, no modem. Use the profile's GI packages."""
import importlib.util
from pathlib import Path
import socket
import tempfile
import time
import unittest
from unittest.mock import Mock, patch

profile = Path(__file__).resolve().parents[1] / 'device-a52q'
source = profile / 'mkosi.extra/usr/lib/bengalos-a52q/loc-follow.py'
spec = importlib.util.spec_from_file_location('bridge', source)
bridge = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bridge)
GLib = bridge.GLib


def run_for(ms):
    loop = GLib.MainLoop()
    GLib.timeout_add(ms, loop.quit)
    loop.run()


class IdleTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = self.temp.name + '/listener'
        self.listener = socket.socket(socket.AF_UNIX)
        self.addCleanup(self.listener.close)
        self.listener.bind(self.path)
        self.listener.listen(8)
        self.start()
        self.server.last_nmea = time.monotonic()
        # The real five-second timer is covered separately below.
        self.assertEqual(bridge.IDLE_EXIT, 5)
        short = patch.object(bridge, 'IDLE_EXIT', 0.1)
        short.start()
        self.addCleanup(short.stop)

    def start(self):
        s = self.server = bridge.LocServer()
        s.client = Mock()
        s.device = Mock()
        s.listen(self.listener.dup())
        self.addCleanup(self.clean, s)
        return s

    def clean(self, s):
        for tag in [s.accept_watch, s.idle_timer, *s.conns.values()]:
            if tag is not None:
                GLib.source_remove(tag)
        for conn in s.conns:
            conn.close()
        s.listener.close()

    def connect(self):
        sock = socket.socket(socket.AF_UNIX)
        self.addCleanup(sock.close)
        sock.settimeout(1)
        sock.connect(self.path)
        run_for(15)
        return sock

    def test_real_delay_without_nmea(self):
        with patch.object(bridge, 'IDLE_EXIT', 5):
            client = self.connect()
            t = time.monotonic()
            client.close()
            run_for(4800)
            self.server.client.stop.assert_not_called()
            run_for(500)
            self.server.client.stop.assert_called_once()
            self.assertLess(time.monotonic() - t, 6)

    def test_last_of_two(self):
        first, second = self.connect(), self.connect()
        first.close()
        run_for(180)
        self.server.client.stop.assert_not_called()
        self.server.broadcast('$GPGSV')
        self.assertEqual(second.recv(40), b'$GPGSV\r\n')
        second.close()
        run_for(180)
        self.server.client.stop.assert_called_once()

    def test_handoff_cancels_expiry(self):
        self.connect().close()
        run_for(40)
        self.assertIsNotNone(self.server.idle_timer)
        client = self.connect()
        run_for(150)
        self.server.client.stop.assert_not_called()
        self.assertIsNone(self.server.idle_timer)
        client.close()
        run_for(180)
        self.server.client.stop.assert_called_once()

    def test_during_stop_next_process_gets_connection(self):
        old = self.server
        self.connect().close()
        run_for(180)
        old.client.stop.assert_called_once()
        new_client = self.connect()
        self.assertFalse(old.conns)
        new = self.start()
        run_for(20)
        new.broadcast('$GPGSV')
        self.assertEqual(new_client.recv(40), b'$GPGSV\r\n')

    def test_full_send_buffer(self):
        slow = self.connect()
        next(iter(self.server.conns)).setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 2048)
        fast = self.connect()
        for _ in range(50):
            self.server.broadcast('$GPGSV')
            self.assertEqual(fast.recv(40), b'$GPGSV\r\n')
        self.assertEqual(len(self.server.conns), 1)
        slow.close()
        fast.close()
        run_for(180)
        self.server.client.stop.assert_called_once()

    def test_disconnect_before_registration(self):
        s = self.server
        s.last_nmea = None
        self.connect().close()
        run_for(180)
        s.client.stop.assert_not_called()
        s.on_register(None, None)
        s.client.stop.assert_called_once()

    def test_reconnect_before_registration(self):
        s = self.server
        s.last_nmea = None
        self.connect().close()
        run_for(180)
        self.connect()
        s.on_register(None, None)
        s.client.stop.assert_not_called()
        self.assertFalse(s.idle_expired)

    def test_repeated_disconnection_does_not_accumulate(self):
        for _ in range(5):
            self.connect().close()
            run_for(40)
            self.assertFalse(self.server.conns)
            self.server.client.stop.assert_not_called()
        run_for(120)
        self.server.client.stop.assert_called_once()

    def test_disconnect_before_write(self):
        self.connect().close()
        self.server.broadcast('$GPGSV')
        run_for(180)
        self.assertFalse(self.server.conns)
        self.server.client.stop.assert_called_once()

    def test_stop_during_startup(self):
        s = self.server
        s.shutdown()
        s.on_engine_lock(None, None)
        s.on_nmea_types(None, None)
        s.on_start(None, None)
        s.on_register(None, None)
        s.client.start.assert_not_called()
        s.client.register_events.assert_not_called()
        s.client.connect.assert_not_called()

    def test_stop_error_still_releases(self):
        s = self.server
        s.client.stop_finish.return_value.get_result.side_effect = GLib.Error('simulated STOP failure')
        s.shutdown()
        s.on_stop(None, None)
        self.assertEqual(s.rc, 1)
        s.device.release_client.assert_called_once()

    def test_release_error(self):
        s = self.server
        s.shutdown()
        s.on_stop(None, None)
        s.client.stop_finish.return_value.get_result.assert_called_once()
        s.device.release_client_finish.return_value = False
        s.on_release(None, None)
        self.assertEqual(s.rc, 1)


if __name__ == '__main__':
    unittest.main()
