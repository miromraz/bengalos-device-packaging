#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Assistance data for the modem GNSS engine: UTC time, gpsOneXTRA orbits and a coarse position.

  gnss-assist.py fetch   download XTRA (when the cached copy is over 20 h old),
                         inject it, inject the time  (a52q-gnss-assist.timer)
  gnss-assist.py start   inject time and a coarse position; inject cached XTRA when
                         the modem's copy runs out within 24 h (it was deleted,
                         or the timer could not run)  (ExecStartPre of a52q-gnss)
  gnss-assist.py selftest

The coarse position is the reference city of the system time zone, good to
some 500 km. It only tells the engine which satellites are above the horizon.

Without XTRA and time the engine has to decode orbits and time from the sky,
which takes longer than the 60 s the acceptance allows. Servers come from the
modem itself (LOC Get Predicted Orbits Data Source); the injection follows
ModemManager 1.24.2 (mm-shared-qmi.c): Inject Predicted Orbits Data, format
XTRA, 1024-byte parts, each part waits for its indication; Inject Xtra Data if
the modem answers NotSupported. Shared with the Pixel 4a port.
"""
import datetime
import fcntl
import os
import re
import signal
import socket
import struct
import subprocess
import sys
import time
import urllib.request

CACHE = "/var/lib/a52q-gnss/xtra3grcej.bin"
# Same file on Qualcomm's other host, reachable when xtracloud.net is not
# (linux-a52q/evidence/gnss.md, XTRA servers).
FALLBACK = [f"https://xtrapath{i}.izatcloud.net/xtra3grcej.bin" for i in (1, 2, 3)]
PART = 1024          # mm-shared-qmi.c MAX_BYTES_PER_REQUEST
REFRESH_H = 20       # re-download after this many hours
LOW_H = 24           # re-inject the cached file when the modem has less left


def log(m):
    print(m, flush=True)


def qmicli(opt):
    try:
        return subprocess.run(["qmicli", "-d", "qrtr://0", opt], capture_output=True,
                              text=True, timeout=10).stdout
    except subprocess.TimeoutExpired:
        return ""


def hours_left(off):
    out = qmicli("--loc-get-predicted-orbits-data-validity")
    m = re.search(r"validity info: (\S+), valid for (\d+) hours", out)
    if not m:
        return 0.0
    start = datetime.datetime.fromisoformat(m[1].replace("Z", "+00:00")).timestamp()
    return (start + int(m[2]) * 3600 - time.time() - off) / 3600


def sntp_offset(packet, t0, t3):
    """seconds to add to the system clock, from one server answer (RFC 4330); None if it is not usable"""
    if len(packet) < 48 or packet[0] & 7 != 4 or packet[0] >> 6 == 3 or not 1 <= packet[1] <= 15:
        return None                                              # not a server, or not synchronized itself
    t1, t2 = (a - 2208988800 + b / 2**32 for a, b in (struct.unpack_from(">II", packet, o) for o in (32, 40)))
    return ((t1 - t0) + (t2 - t3)) / 2


def clock_offset():
    """Prefer a synchronized clock. Otherwise require agreement from two servers."""
    try:
        synced = subprocess.run(["timedatectl", "show", "-p", "NTPSynchronized", "--value"],
                                capture_output=True, text=True, timeout=2)
        if synced.returncode == 0 and synced.stdout.strip() == "yes":
            return 0.0
    except (OSError, subprocess.TimeoutExpired):
        pass
    seen = []
    for host in ("pool.ntp.org", "time.cloudflare.com", "time.google.com"):
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                s.settimeout(2)
                s.connect((host, 123))  # resolve before taking the round-trip time
                stamp = os.urandom(8)
                t0 = time.time()
                s.send(b"\x23" + bytes(39) + stamp)
                packet = s.recv(48)
                t3 = time.time()
                if packet[24:32] != stamp or not 0 <= t3 - t0 <= 1:
                    continue
                off = sntp_offset(packet, t0, t3)
        except OSError:
            continue
        if off is not None and any(abs(off - o) < 1 for o in seen):
            return off
        if off is not None:
            seen.append(off)
    return None


def inject_time(off):
    if off is None:   # a wrong time hurts more than none
        return log("time: no two time servers agree, not injected")
    ms = int((time.time() + off) * 1000)
    err = loc_call(0x0038, ((0x01, struct.pack("<Q", ms)), (0x02, struct.pack("<I", 500))))    # ms since 1970, uncertainty in ms
    log(f"time: system clock is {-off:+.1f} s off, " + ("network time injected" if not err else f"refused, {err}"))


def zone_position(tab="/usr/share/zoneinfo/zone1970.tab", link="/etc/localtime"):
    """(latitude, longitude) of the system time zone, None for UTC and the like"""
    zone = os.path.realpath(link).partition("zoneinfo/")[2]
    try:
        with open(tab) as f:
            rows = [r.rstrip("\n").split("\t") for r in f if not r.startswith("#")]
    except OSError:
        return None
    for r in rows:
        if len(r) >= 3 and zone and r[2] == zone:
            p = re.fullmatch(r"([+-])(\d{2})(\d{2})(\d{2})?([+-])(\d{3})(\d{2})(\d{2})?", r[1])
            if not p:
                return None
            return tuple((-1 if p[i] == "-" else 1) * (int(p[i + 1]) + int(p[i + 2]) / 60 + int(p[i + 3] or 0) / 3600)
                         for i in (1, 5))
    return None


def loc_request(msg, tlvs, txn=1):
    """a QMI LOC request; message and TLV numbers from libqmi data/qmi-service-loc.json"""
    t = b"".join(struct.pack("<BH", k, len(v)) + v for k, v in tlvs)
    return struct.pack("<BHHH", 0, txn, msg, len(t)) + t


def tlv(msg, want):
    p = 7
    while p + 3 <= len(msg):
        k, n = struct.unpack_from("<BH", msg, p)
        if k == want:
            return msg[p + 3:p + 3 + n]
        p += 3 + n
    return b""


def loc_call(msg, tlvs):
    """send one request, wait for the answer and the engine's own status; None or the error"""
    try:
        listing = subprocess.run(["qrtr-lookup"], capture_output=True, text=True, timeout=3).stdout
    except (OSError, subprocess.TimeoutExpired):
        return "LOC lookup failed"
    m = re.search(r"^\s*16\s+\d+\s+\d+\s+(\d+)\s+(\d+)", listing, re.M)
    if not m:
        return "no LOC service"
    try:
        with socket.socket(socket.AF_QIPCRTR, socket.SOCK_DGRAM) as s:
            s.settimeout(5)
            s.sendto(loc_request(msg, tlvs), (int(m[1]), int(m[2])))
            code, err = struct.unpack("<HH", tlv(s.recv(4096), 0x02))
            if code == 0:
                err = struct.unpack("<I", tlv(s.recv(4096), 0x01))[0]
    except (OSError, struct.error) as e:
        return str(e) or type(e).__name__
    return f"error {err}" if code or err else None


def inject_position():
    pos = zone_position()
    if not pos:
        return log("position: no time zone city, not injected")
    err = loc_call(0x0039, ((0x10, struct.pack("<d", pos[0])), (0x11, struct.pack("<d", pos[1])),
                            (0x12, struct.pack("<f", 500e3)), (0x13, b"\x44")))      # metres, 68 % confidence
    log("position: time zone city injected" if not err else f"position: refused, {err}")


def selftest():
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        check_fixtures(d)
    print("selftest ok")


def check_fixtures(d):
    os.makedirs(d + "/zoneinfo/Test")
    open(d + "/zoneinfo/Test/City", "w").close()
    os.symlink(d + "/zoneinfo/Test/City", d + "/localtime")
    with open(d + "/tab", "w") as f:
        f.write("# x\nAA\t-0130+01015\tTest/Other\nAA,BB\t+123015-0453000\tTest/City\tcomment\n")
    lat, lon = zone_position(d + "/tab", d + "/localtime")
    assert abs(lat - 12.504167) < 1e-5 and lon == -45.5
    assert zone_position(d + "/tab", d + "/none") is None
    q = loc_request(0x39, ((0x11, struct.pack("<d", lon)), (0x13, b"\x44")))
    assert struct.unpack_from("<BHHH", q) == (0, 1, 0x39, len(q) - 7) and tlv(q, 0x11) == struct.pack("<d", -45.5)
    assert tlv(q, 0x13) == b"\x44" and tlv(q, 0x77) == b""
    # server 10 s ahead, 0.2 s on the way in each direction
    ntp = lambda first, stratum, t: bytes([first, stratum]) + bytes(30) + 2 * struct.pack(">II", int(t) + 2208988800, int(t % 1 * 2**32))
    assert abs(sntp_offset(ntp(0x24, 2, 1010.2), 1000.0, 1000.4) - 10) < 1e-6
    assert sntp_offset(ntp(0xe4, 2, 1010.2), 1000, 1000.4) is None and sntp_offset(ntp(0x24, 0, 1010.2), 1000, 1000.4) is None
    assert sntp_offset(b"x", 0, 0) is None


def fetch():
    if os.path.exists(CACHE) and time.time() - os.path.getmtime(CACHE) < REFRESH_H * 3600:
        return CACHE
    servers = re.findall(r"Server \d+: '([^']+)'", qmicli("--loc-get-predicted-orbits-data-source"))
    for url in servers + FALLBACK:
        try:
            data = urllib.request.urlopen(url, timeout=30).read()
        except OSError as e:
            log(f"{url}: {e}")
            continue
        if len(data) < 1024:
            log(f"{url}: only {len(data)} bytes")
            continue
        os.makedirs(os.path.dirname(CACHE), exist_ok=True)
        with open(CACHE + ".new", "wb") as f:
            f.write(data)
        log(f"xtra: {len(data)} bytes from {url}")
        return CACHE + ".new"   # main() keeps it once the modem took it
    return False


def inject_xtra(data, wait=120):
    import gi
    gi.require_version("Qmi", "1.0")
    gi.require_version("Qrtr", "1.0")
    from gi.repository import GLib, Qmi, Qrtr

    parts = (len(data) + PART - 1) // PART
    loop = GLib.MainLoop()
    st = {"rc": 1, "n": 0, "kind": "predicted_orbits_data"}

    def done(msg, rc=1):
        log(msg)
        st["rc"] = rc
        loop.quit()

    def send(n):
        st["n"] = n
        k = st["kind"]
        i = (Qmi.MessageLocInjectPredictedOrbitsDataInput if k == "predicted_orbits_data"
             else Qmi.MessageLocInjectXtraDataInput).new()
        i.set_total_size(len(data))
        i.set_total_parts(parts)
        i.set_part_number(n)
        i.set_part_data(list(data[(n - 1) * PART:n * PART]))
        if k == "predicted_orbits_data":
            i.set_format_type(Qmi.LocPredictedOrbitsDataFormat.XTRA)
        getattr(cli, "inject_" + k)(i, 10, None, on_ack, None)

    def on_ack(c, res, _):
        try:
            getattr(c, f"inject_{st['kind']}_finish")(res).get_result()
        except GLib.Error as e:
            if st["n"] == 1 and st["kind"] == "predicted_orbits_data" and \
                    "protocol" in e.domain and e.code == int(Qmi.ProtocolError.NOTSUPPORTED):
                log("xtra: predicted orbits not supported, using Inject Xtra Data")
                st["kind"] = "xtra_data"
                return send(1)
            done(f"xtra: part {st['n']}: {e.message}")

    def on_ind(_c, out, kind):
        if kind != st["kind"]:
            return
        try:
            s = out.get_indication_status()
        except GLib.Error as e:
            return done(f"xtra: part {st['n']} indication: {e.message}")
        if s != Qmi.LocIndicationStatus.SUCCESS:
            return done(f"xtra: part {st['n']}/{parts} status {s}")
        if st["n"] == parts:
            return done(f"xtra: {parts} parts injected ({st['kind']})", 0)
        send(st["n"] + 1)

    def on_alloc(d, res):
        nonlocal cli
        try:
            cli = d.allocate_client_finish(res)
        except GLib.Error as e:
            return done(f"LOC client: {e.message}")
        cli.connect("inject-predicted-orbits-data", on_ind, "predicted_orbits_data")
        cli.connect("inject-xtra-data", on_ind, "xtra_data")
        send(1)

    def on_open(d, res):
        try:
            d.open_finish(res)
        except GLib.Error as e:
            return done(f"QMI open: {e.message}")
        d.allocate_client(Qmi.Service.LOC, Qmi.CID_NONE, 15, None, on_alloc)

    def on_new(_s, res):
        nonlocal dev
        try:
            dev = Qmi.Device.new_from_node_finish(res)
        except GLib.Error as e:
            return done(f"QMI device: {e.message}")
        dev.open(Qmi.DeviceOpenFlags.EXPECT_INDICATIONS, 15, None, on_open)

    def on_bus(_s, res):
        try:
            node = Qrtr.Bus.new_finish(res).get_node(node_id)
        except GLib.Error as e:
            return done(f"qrtr bus: {e.message}")
        if node is None:
            return done("qrtr bus: no modem node")
        Qmi.Device.new_from_node(node, None, on_new)

    dev = cli = None
    _, node_id = Qrtr.get_node_for_uri("qrtr://0")
    Qrtr.Bus.new(5000, None, on_bus)
    def on_timeout():
        st["tid"] = None
        done(f"xtra: timeout at part {st['n']}/{parts}")
        return False

    st["tid"] = GLib.timeout_add_seconds(wait, on_timeout)
    loop.run()
    if st["tid"]:
        GLib.source_remove(st["tid"])
    if cli is not None:  # 5 s QMI timeout; the extra source makes sure we never hang here
        dev.release_client(cli, Qmi.DeviceReleaseClientFlags.RELEASE_CID, 5, None,
                           lambda *_: loop.quit())

        def give_up():
            st["t"] = None
            loop.quit()
            return False

        st["t"] = GLib.timeout_add_seconds(7, give_up)
        loop.run()
        if st["t"]:
            GLib.source_remove(st["t"])
    return st["rc"]


def main():
    mode = sys.argv[1] if len(sys.argv) > 1 else ""
    if mode == "selftest":
        return selftest()
    if mode not in ("fetch", "start"):
        sys.exit(__doc__)
    # ExecStartPre=- must finish before the service start timeout even if DNS
    # stalls or the periodic fetch is still downloading an orbit file.
    if mode == "start":
        signal.alarm(45)
    lock = open("/run/a52q-gnss-assist.lock", "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | (fcntl.LOCK_NB if mode == "start" else 0))
    except BlockingIOError:
        log("assist: periodic refresh running, continuing GNSS start")
        return 0
    m = re.search(r"Mode: '([^']+)'", qmicli("--dms-get-operating-mode"))
    mode_ = m[1] if m else "unknown"
    # In DMS 'offline' the modem's radio is off: the engine only reports phantom
    # satellites and never fixes (DEBUG.md 2026-12-01). Leaving offline needs a
    # modem restart, which is not this tool's call.
    log(f"modem operating mode: {mode_}" + (" -- RADIO OFF, GNSS cannot receive; restart the modem"
                                            if mode_ == "offline" else ""))
    off = clock_offset()
    left = hours_left(off or 0)
    log(f"xtra: modem copy valid for {left:.0f} more hours")
    rc = 0
    if mode == "fetch":
        path = fetch()
        if not path:
            log("xtra: no server answered")
            rc = 1
        elif inject_xtra(open(path, "rb").read()) != 0:
            rc = 1
        elif path != CACHE:
            os.replace(path, CACHE)
    elif left < LOW_H and os.path.exists(CACHE) and \
            time.time() - os.path.getmtime(CACHE) < 7 * 24 * 3600:
        rc = inject_xtra(open(CACHE, "rb").read(), 30)
    inject_time(off)
    if mode == "start":
        inject_position()
    log(f"xtra: modem copy now valid for {hours_left(off or 0):.0f} more hours")
    return rc


if __name__ == "__main__":
    sys.exit(main())
