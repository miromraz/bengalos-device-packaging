#!/usr/bin/env python3
"""Self-check for loc-follow.py's FixGate. Runs anywhere (gi is stubbed):
python3 tests/test_fixgate.py"""
import importlib.util
import os
import sys
import types

gi = types.ModuleType("gi")
gi.require_version = lambda *_: None
gi.repository = types.ModuleType("gi.repository")
for n in ("Qmi", "Qrtr", "GLib", "Gio"):
    setattr(gi.repository, n, None)
sys.modules.update({"gi": gi, "gi.repository": gi.repository})
spec = importlib.util.spec_from_file_location(
    "loc_follow", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "device-a52q", "mkosi.extra", "usr", "lib", "bengalos-a52q", "loc-follow.py"))
lf = importlib.util.module_from_spec(spec)
spec.loader.exec_module(lf)

# synthetic input: GGA quality 0, RMC status A (the leak)
GGA0 = "$GPGGA,120000.00,,,,,0,,,,,,,,*6B"
RMC_A = "$GPRMC,120000.00,A,0100.000000,N,00100.000000,E,0.0,,010100,,,A*00"
GGA1 = "$GPGGA,120001.00,0100.000000,N,00100.000000,E,1,08,0.9,250.0,M,45.0,M,,*00"
RMC1 = "$GPRMC,120001.00,A,0100.000000,N,00100.000000,E,0.0,,010100,,,A*00"
GGA6 = "$GPGGA,120002.00,0100.000000,N,00100.000000,E,6,00,,250.0,M,45.0,M,,*00"
RMC6 = "$GPRMC,120002.00,A,0100.000000,N,00100.000000,E,0.0,,010100,,,E*00"
GSV = "$GPGSV,4,1,13,01,10,050,20,02,20,100,,03,30,150,,04,40,200,*00"

g = lf.FixGate()
assert g.feed(GSV) == GSV                      # other sentences pass through
assert g.feed(GGA0) is None and g.feed(RMC_A) is None   # no fix: nothing leaks
assert g.feed(GGA6) is None and g.feed(RMC6) is None    # estimated: withheld
assert g.feed(GGA1) is None                    # held until its RMC arrives
assert g.feed(RMC1) == GGA1 + "\r\n" + RMC1    # pair, one write
assert g.feed(RMC1) is None and g.feed(GGA1) == GGA1 + "\r\n" + RMC1  # RMC first works too
assert g.feed(GGA1) is None and g.feed(RMC_A) is None   # different epochs never pair
print("FixGate ok")
