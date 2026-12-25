"""Run on a signed usr-verity-sig.raw, its trusted PEM and an unrelated public PEM."""
import json
from pathlib import Path
import runpy
import sys

check = runpy.run_path(str(Path(__file__).with_name("check-image.py")))["check_root"]
path, trusted, other = map(Path, sys.argv[1:])
record = json.loads(path.read_bytes().rstrip(b"\0"))
root = check(record, trusted)
different = ("1" if root[0] == "0" else "0") + root[1:]
for name, data, cert in (
    ("missing signature", {"rootHash": root}, trusted),
    ("invalid signature encoding", dict(record, signature="?"), trusted),
    ("different root", dict(record, rootHash=different), trusted),
    ("wrong signer", record, other),
):
    try:
        check(data, cert)
    except SystemExit as error:
        if not str(error).startswith("FAIL "):
            raise
        print("PASS refused", name)
    else:
        raise SystemExit("FAIL accepted " + name)
