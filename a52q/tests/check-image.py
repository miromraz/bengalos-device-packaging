"""Check the split review27 image offline. Requires python3-pefile, sbverify, OpenSSL 3 and veritysetup.

The caller supplies the trusted build certificate. This does not test boot policy.
"""
import argparse
import base64
import binascii
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import re
import subprocess

import pefile


KERNEL = "7.4.0-sm7125-a52q-review27"
# Same input hashes as kernel/package.sh
PAYLOADS = {
    b".linux": "d240eea596ad9eb8a1d0ce89fe3daafd886c555bd7d6fe41880d83896bb85d79",
    b".dtb": "d9b53019b9b3ea9e0ac043f59ccc7603c501cdcefe7e412e4450b4234c46e647",
}


def require(ok, message):
    if not ok:
        raise SystemExit(f"FAIL {message}")


def check_root(record, certificate):
    root = record.get("rootHash")
    require(isinstance(root, str) and re.fullmatch("[0-9a-f]{64}", root), "invalid root hash")
    encoded = record.get("signature")
    require(isinstance(encoded, str) and encoded, "missing root signature")
    try:
        signature = base64.b64decode(encoded, validate=True)
    except (ValueError, binascii.Error):
        raise SystemExit("FAIL invalid root signature encoding") from None
    # mkosi signs the ASCII hash without a newline. Require the externally
    # supplied signer even if the CMS object includes other certificates.
    with TemporaryDirectory() as work:
        content = Path(work) / "root"
        content.write_bytes(root.encode("ascii"))
        result = subprocess.run([
            "openssl", "cms", "-verify", "-binary", "-inform", "DER", "-content", content,
            "-nointern", "-certfile", certificate, "-CAfile", certificate,
            "-no-CApath", "-no-CAstore", "-purpose", "any",
        ], input=signature, stdout=subprocess.DEVNULL)
        require(result.returncode == 0, "root signature verification")
    return root


def check_kernel(data, certificate):
    # mkosi signs the review27 PE kernel before embedding it. Verify the signed
    # bytes first. Compare the original input separately from the signing data.
    with TemporaryDirectory() as work:
        kernel = Path(work) / "kernel.efi"
        kernel.write_bytes(data)
        subprocess.run(["sbverify", "--cert", certificate, kernel], check=True)
    with pefile.PE(data=data, fast_load=True) as kernel:
        header = kernel.OPTIONAL_HEADER
        cert = header.DATA_DIRECTORY[pefile.DIRECTORY_ENTRY["IMAGE_DIRECTORY_ENTRY_SECURITY"]]
        require(cert.Size and cert.VirtualAddress + cert.Size == len(data),
                "expected an appended kernel certificate table")
        original = bytearray(data[:cert.VirtualAddress])
        # These fields are zero in the unsigned review27 build.
        checksum = header.get_field_absolute_offset("CheckSum")
        original[checksum:checksum+4] = bytes(4)
        offset = cert.get_file_offset()
        original[offset:offset+8] = bytes(8)
        require(hashlib.sha256(original).hexdigest() == PAYLOADS[b".linux"],
                "kernel payload differs from review27")


def check_uki(path, version, root, certificate):
    subprocess.run(["sbverify", "--cert", certificate, path], check=True)
    with pefile.PE(str(path), fast_load=True) as pe:
        require(pe.FILE_HEADER.Machine == 0xAA64, "expected an ARM64 UKI")

        def section(name):
            matches = [s for s in pe.sections if s.Name.rstrip(b"\0") == name]
            require(len(matches) == 1, f"expected one {name!r} section")
            s = matches[0]
            require(0 < s.Misc_VirtualSize <= s.SizeOfRawData and
                    s.PointerToRawData + s.SizeOfRawData <= path.stat().st_size,
                    f"empty or truncated {name!r}")
            return s

        check_kernel(section(b".linux").get_data(ignore_padding=True), certificate)
        dtb = section(b".dtb").get_data(ignore_padding=True)
        require(hashlib.sha256(dtb).hexdigest() == PAYLOADS[b".dtb"], "device tree differs from review27")
        require(section(b".uname").get_data(ignore_padding=True).rstrip(b"\0") == KERNEL.encode(), "kernel release")
        section(b".initrd")
        # A UKI may carry additional debug profiles. Inspect the default.
        args = next((s.get_data().rstrip(b"\0").decode().split() for s in pe.sections
                     if s.Name.rstrip(b"\0") == b".cmdline"), [])
        require(f"usrhash={root}" in args, "missing build root hash in UKI")
        labels = [p for a in args if a.startswith("systemd.image_filter=")
                  for p in a.split("=", 1)[1].split(":")]
        for part, suffix in (("usr", ""), ("usr-verity", "-v"), ("usr-verity-sig", "-vs")):
            require(f"{part}=BengalOS-{version}{suffix}" in labels, f"{part} label")
        if "usrhash=" in args or any("usr=unprotected" in a for a in args):
            print("WARNING default profile clears usrhash or allows unprotected /usr")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("version")
    parser.add_argument("certificate", type=Path, help="trusted build certificate (PEM)")
    args = parser.parse_args()
    require(re.fullmatch(r"[0-9]+(?:\.[0-9]+)+", args.version), "invalid image version")

    def artifact(suffix):
        path = args.directory / f"BengalOS_{args.version}.{suffix}"
        require(path.is_file() and path.stat().st_size, f"missing or empty {path.name}")
        return path

    manifest = json.loads(artifact("manifest").read_text())
    config = manifest["config"]
    require(config["version"] == args.version and config["architecture"] == "arm64",
            "manifest version or architecture")
    packages = {p["name"]: p["version"] for p in manifest["packages"]}
    for name in ("linux-image-" + KERNEL, "modemmanager", "phosh"):
        require(name in packages, f"missing {name}")
    for name in ("bengalos-base", "bengalos-hw-support-qcom"):
        require(packages.get(name) == "0.0.7", f"expected {name} 0.0.7")
    record = json.loads(artifact("usr-verity-sig.raw").read_bytes().rstrip(b"\0"))
    require(isinstance(record, dict), "invalid root signature record")
    root = check_root(record, args.certificate)
    check_uki(artifact("efi"), args.version, root, args.certificate)
    subprocess.run(["veritysetup", "verify", artifact("usr.raw"),
                    artifact("usr-verity.raw"), root], check=True)
    print("PASS review27 payloads, default boot labels, packages, signed root and /usr hash tree")


if __name__ == "__main__":
    main()
