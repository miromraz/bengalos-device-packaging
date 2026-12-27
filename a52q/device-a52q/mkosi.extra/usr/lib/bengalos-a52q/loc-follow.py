#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Modem GNSS (QMI LOC) -> NMEA for geoclue.

Socket-activated by a52q-gnss.socket: owns one QMI LOC client for the whole
start -> register -> listen lifecycle (a LOC session dies with the client that
started it, which is why qmicli cannot do this), writes filtered NMEA to
the connected clients, and stops the engine IDLE_EXIT seconds after the last
client leaves. Based on the shared Pixel 4a bridge. On modem silence it stops the
session so the next socket connection starts a fresh one.

SET_NMEA_TYPES -> START(session 0x10) -> REGISTER_EVENTS(NMEA) as in
ModemManager's mm-shared-qmi.c, after SET_ENGINE_LOCK=none as on the previous
A52 bridge. "none" also allows positioning requests from the network.
"""
import os
import re
import signal
import socket
import sys

import gi
gi.require_version("Qmi", "1.0")
gi.require_version("Qrtr", "1.0")
from gi.repository import Qmi, Qrtr, GLib, GLibUnix  # noqa: E402

SESSION_ID = 0x10   # ModemManager's DEFAULT_LOC_SESSION_ID
IDLE_EXIT = 5       # allow a short handoff between location clients
SILENT_EXIT = 30    # seconds without NMEA (one batch a second) before giving up
# GGA fix quality that is a real position: GPS, DGPS, RTK fixed, RTK float.
# Not 0 (none), 6 (estimated/dead reckoning), 7 (manual), 8 (simulation).
VALID_GGA = {"1", "2", "4", "5"}


def log(msg):
    print(msg, flush=True)


def valid_angle(value, limit):
    """NMEA uses ddmm or dddmm with optional fractional minutes."""
    digits = len(str(limit))
    if not re.fullmatch(rf"[0-9]{{{digits}}}[0-5][0-9](?:\.[0-9]+)?", value):
        return False
    degrees = int(value[:digits])
    return degrees < limit or (degrees == limit and not value[digits:].strip("0."))


class FixGate:
    """Pass GGA + RMC on only for epochs with a real fix, as one write.

    geoclue 2.8.2 takes any GGA quality except 0, and turns any RMC with status
    A into an RMC-only location of 5 m accuracy (gclue-location.c:636,687,714).
    Indoors the modem sends RMC A next to GGA quality 0, which geoclue served
    as a confident wrong position. So: hold the epoch's GGA and RMC until both
    have arrived with the same UTC time, drop the pair unless the GGA quality is
    a real fix, and send them together so geoclue reads them in one batch
    (gclue-nmea-source.c:721-766). Other sentences pass straight through.
    """

    def __init__(self):
        self.gga = self.rmc = None

    def feed(self, s):
        if not s.startswith("$") or "\r" in s or "\n" in s:
            return None  # one sentence per call, even for batched indications
        kind = s[3:6]
        if kind not in ("GGA", "RMC"):
            return s
        f = s.split("*")[0].split(",")
        if len(f) < 2 or not re.fullmatch(r"(?:[01][0-9]|2[0-3])[0-5][0-9][0-5][0-9](?:\.[0-9]+)?", f[1]):
            return None
        if kind == "GGA":
            # A quality flag with an empty position must not release an RMC-only fix.
            valid = (len(f) >= 9 and f[6] in VALID_GGA
                     and valid_angle(f[2], 90) and f[3] in ("N", "S")
                     and valid_angle(f[4], 180) and f[5] in ("E", "W"))
            self.gga = (f[1], s, valid)
        else:
            self.rmc = (f[1], s)
        if not (self.gga and self.rmc and self.gga[0] == self.rmc[0]):
            return None
        (_, gga, fix), (_, rmc) = self.gga, self.rmc
        self.gga = self.rmc = None
        return gga.rstrip("\r\n") + "\r\n" + rmc if fix else None


class LocServer:
    def __init__(self):
        self.conns = {}
        self.listener = None
        self.accept_watch = self.idle_timer = None
        self.idle_expired = False
        self.loop = GLib.MainLoop()
        self.device = self.client = None
        self.stopping = False
        self.gate = FixGate()
        self.fixed = False
        self.rc = 0
        self.last_nmea = None
        self.started = GLib.get_monotonic_time() / 1e6

    def run(self):
        if os.environ.get("LISTEN_FDS") != "1" or os.environ.get("LISTEN_PID") != str(os.getpid()):
            log("must be started by a52q-gnss.socket")
            return 1
        self.listen(socket.socket(fileno=3))
        GLibUnix.signal_add(GLib.PRIORITY_DEFAULT, signal.SIGTERM, self.shutdown)
        GLib.timeout_add_seconds(10, self.on_idle_check)

        _, node_id = Qrtr.get_node_for_uri("qrtr://0")
        Qrtr.Bus.new(5000, None, lambda _s, res: self.on_bus(res, node_id))
        self.loop.run()
        return self.rc

    # ---- clients ----
    def listen(self, listener):
        self.listener = listener
        listener.setblocking(False)
        self.accept_watch = GLibUnix.fd_add_full(
            GLib.PRIORITY_DEFAULT, listener.fileno(), GLib.IOCondition.IN, self.on_incoming)
        self.arm_idle()

    def arm_idle(self):
        if not self.conns and not self.stopping and self.idle_timer is None:
            self.idle_timer = GLib.timeout_add(IDLE_EXIT * 1000, self.on_idle_timeout)

    def on_incoming(self, _fd, _condition, *_):
        try:
            conn, _ = self.listener.accept()
        except (BlockingIOError, ConnectionAbortedError):
            return GLib.SOURCE_CONTINUE
        except OSError as e:
            self.fail("GNSS accept", e.strerror)
            self.accept_watch = None
            return GLib.SOURCE_REMOVE
        conn.setblocking(False)
        closed = GLib.IOCondition.HUP | GLib.IOCondition.ERR | GLib.IOCondition.NVAL
        self.conns[conn] = GLibUnix.fd_add_full(
            GLib.PRIORITY_DEFAULT, conn.fileno(), closed, self.on_disconnect, conn)
        if self.idle_timer is not None:
            GLib.source_remove(self.idle_timer)
            self.idle_timer = None
        self.idle_expired = False
        return GLib.SOURCE_CONTINUE

    def on_disconnect(self, _fd, _condition, conn):
        self.conns.pop(conn)
        conn.close()
        self.arm_idle()
        return GLib.SOURCE_REMOVE

    def broadcast(self, line):
        data = (line.rstrip("\r\n") + "\r\n").encode()
        for conn in list(self.conns):
            # One slow reader must not stall QMI or other clients. Drop it
            # on backpressure instead of sending a partial sentence later.
            try:
                conn.sendall(data)
            except OSError:
                GLib.source_remove(self.conns[conn])
                self.on_disconnect(None, None, conn)

    def on_idle_timeout(self):
        self.idle_timer = None
        if not self.conns:
            # START and REGISTER may still be in flight. Finish the setup
            # chain before sending STOP, unless a new client cancels idle.
            self.idle_expired = True
            if self.last_nmea is not None:
                log("no clients, stopping the engine")
                self.shutdown()
        return GLib.SOURCE_REMOVE

    def on_idle_check(self):
        if self.last_nmea is not None and GLib.get_monotonic_time() / 1e6 - self.last_nmea >= SILENT_EXIT:
            log(f"modem: no NMEA for {SILENT_EXIT} s, stopping the engine")
            self.shutdown()
            return GLib.SOURCE_REMOVE
        return GLib.SOURCE_CONTINUE

    # ---- QMI setup chain ----
    def fail(self, what, err):
        log(f"{what}: {err}")
        self.rc = 1
        self.quit()

    def on_bus(self, res, node_id):
        try:
            node = Qrtr.Bus.new_finish(res).get_node(node_id)
        except GLib.Error as e:
            return self.fail("qrtr bus", e.message)
        if node is None:
            return self.fail("qrtr bus", f"no modem node {node_id}")
        Qmi.Device.new_from_node(node, None, self.on_new)

    def on_new(self, _src, res):
        try:
            self.device = Qmi.Device.new_from_node_finish(res)
        except GLib.Error as e:
            return self.fail("QMI device", e.message)
        self.device.connect("device-removed", lambda _d: self.fail("modem", "went away"))
        self.device.open(Qmi.DeviceOpenFlags.EXPECT_INDICATIONS, 15, None, self.on_open)

    def on_open(self, _src, res):
        try:
            self.device.open_finish(res)
        except GLib.Error as e:
            return self.fail("QMI open", e.message)
        self.device.allocate_client(Qmi.Service.LOC, Qmi.CID_NONE, 15, None, self.on_alloc)

    def on_alloc(self, _src, res):
        try:
            self.client = self.device.allocate_client_finish(res)
        except GLib.Error as e:
            return self.fail("LOC client", e.message)
        i = Qmi.MessageLocSetEngineLockInput.new()
        i.set_lock_type(Qmi.LocLockType.NONE)
        self.client.set_engine_lock(i, 10, None, self.on_engine_lock)

    def on_engine_lock(self, _src, res):
        if self.stopping:
            return
        try:
            self.client.set_engine_lock_finish(res).get_result()
        except GLib.Error as e:
            log(f"engine lock (non-fatal): {e.message}")
        t = Qmi.LocNmeaType
        i = Qmi.MessageLocSetNmeaTypesInput.new()
        i.set_nmea_types(t.GGA | t.RMC | t.GSV | t.GSA | t.VTG)
        self.client.set_nmea_types(i, 10, None, self.on_nmea_types)

    def on_nmea_types(self, _src, res):
        if self.stopping:
            return
        try:
            self.client.set_nmea_types_finish(res).get_result()
        except GLib.Error as e:
            log(f"NMEA types (non-fatal): {e.message}")
        i = Qmi.MessageLocStartInput.new()
        i.set_session_id(SESSION_ID)
        i.set_fix_recurrence_type(Qmi.LocFixRecurrenceType.PERIODIC_FIXES)
        i.set_minimum_interval_between_position_reports(1000)
        i.set_intermediate_report_state(Qmi.LocIntermediateReportState.DISABLE)
        self.client.start(i, 10, None, self.on_start)

    def on_start(self, _src, res):
        if self.stopping:
            return
        try:
            self.client.start_finish(res).get_result()
        except GLib.Error as e:
            return self.fail("LOC start", e.message)
        i = Qmi.MessageLocRegisterEventsInput.new()
        i.set_event_registration_mask(Qmi.LocEventRegistrationFlag.NMEA)
        self.client.register_events(i, 10, None, self.on_register)

    def on_register(self, _src, res):
        if self.stopping:
            return
        try:
            self.client.register_events_finish(res).get_result()
        except GLib.Error as e:
            return self.fail("LOC register", e.message)
        self.client.connect("nmea", self.on_nmea)
        self.last_nmea = GLib.get_monotonic_time() / 1e6
        log("GNSS engine running")
        if self.idle_expired:
            self.shutdown()

    def on_nmea(self, _client, out):
        # libqmi's GI getter returns either the string or (ok, string)
        try:
            r = out.get_nmea_string()
        except GLib.Error:
            return
        s = r[1] if isinstance(r, tuple) else r
        if not s or not s.strip():
            return
        self.last_nmea = GLib.get_monotonic_time() / 1e6
        for line in s.splitlines():
            filtered = self.gate.feed(line.strip())
            if not filtered:
                continue
            if not self.fixed and filtered[3:6] == "GGA":
                self.fixed = True
                log(f"first fix {GLib.get_monotonic_time() / 1e6 - self.started:.1f} s after start")
            self.broadcast(filtered)

    # ---- shutdown: STOP the session, release the client ----
    def shutdown(self):
        if self.stopping:
            return GLib.SOURCE_REMOVE
        self.stopping = True
        # Stop accepting before the asynchronous STOP. systemd owns the
        # listener and will pass queued connections to the next service.
        if self.accept_watch is not None:
            GLib.source_remove(self.accept_watch)
            self.accept_watch = None
        if self.idle_timer is not None:
            GLib.source_remove(self.idle_timer)
            self.idle_timer = None
        if self.client is None:
            self.quit()
            return GLib.SOURCE_REMOVE
        i = Qmi.MessageLocStopInput.new()
        i.set_session_id(SESSION_ID)
        self.client.stop(i, 10, None, self.on_stop)
        return GLib.SOURCE_REMOVE

    def on_stop(self, _src, res):
        try:
            self.client.stop_finish(res).get_result()
            log("GNSS stop acknowledged")
        except GLib.Error as e:
            log(f"LOC stop failed: {e.message}")
            self.rc = 1
        self.device.release_client(self.client, Qmi.DeviceReleaseClientFlags.RELEASE_CID,
                                   10, None, self.on_release)

    def on_release(self, _src, res):
        try:
            if not self.device.release_client_finish(res):
                self.rc = 1
        except GLib.Error as e:
            log(f"LOC release failed: {e.message}")
            self.rc = 1
        self.quit()

    def quit(self):
        if self.loop.is_running():
            self.loop.quit()


if __name__ == "__main__":
    sys.exit(LocServer().run())
