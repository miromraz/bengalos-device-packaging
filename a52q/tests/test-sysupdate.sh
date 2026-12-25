#!/bin/bash
# Run inside an unprivileged build container. Only a disposable file is targeted.
set -euo pipefail
export LC_ALL=C.UTF-8
profiles=$(realpath "${1:?pass prepared mkosi.profiles directory}")
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
cd "$work"
mkdir defs source
disk=$work/test.raw
truncate -s 64M "$disk"
types=(c23ce4ff-44bd-4b00-b2d4-b41b3419e02a 6e11a4e7-fbca-4ded-b9e9-e1a512bb664e b0e01050-ee5f-4390-949a-9101b17104e9)
{
    echo 'label: gpt'
    suffixes=(-vs -v '')
    for i in 0 1 2; do echo "size=8M, type=${types[$i]}, name=BengalOS-1${suffixes[$i]}"; done
    for guid in "${types[@]}"; do echo "size=8M, type=$guid, name=_empty"; done
} | sfdisk --sector-size 4096 "$disk" >/dev/null
idx=0
for name in 10-usr-verity-sig 11-usr-verity 12-usr; do
    kind=${name#*-}
    def=$profiles/device-a52q/mkosi.extra/usr/lib/sysupdate.d/$name.transfer
    # Require exact parity with the base except the GPT attribute.
    sed 's/^PartitionFlags=0x1000000000000000$/PartitionFlags=0/' "$def" |
        cmp - "$profiles/image-immutable/mkosi.extra/usr/lib/sysupdate.d/$name.transfer"
    # Local synthetic inputs. Pin ARM64 GPT types even on an x86 build host.
    sed -e 's/^ProtectVersion=%A$/ProtectVersion=1/' \
        -e 's/^Type=url-file$/Type=regular-file/' -e "s|^Path=https://.*|Path=$work/source/|" \
        -e "s|^Path=auto$|Path=$disk|" -e 's/%M/BengalOS/g' -e 's/\.raw\.xz$/.raw/' \
        -e "s/^MatchPartitionType=$kind$/MatchPartitionType=${types[$idx]}/" \
        "$def" >"defs/$name.transfer"
    grep -Fxq "Path=$disk" "defs/$name.transfer"
    grep -Fxq "Path=$work/source/" "defs/$name.transfer"
    test "$(grep -c '^Path=' "defs/$name.transfer")" -eq 2
    printf 'A52 synthetic %s\n' "$kind" >"source/BengalOS_2.$kind.raw"
    idx=$((idx+1))
done
/usr/lib/systemd/systemd-sysupdate --definitions="$work/defs" update 2
python3 -E - "$disk" <<'PY'
from pathlib import Path
import struct
import sys
import zlib

with open(sys.argv[1], 'rb') as f:
    for lba in (1, 16383):
        f.seek(lba * 4096)
        header = f.read(92)
        assert header[:8] == b'EFI PART'
        pos, count, size, crc = struct.unpack_from('<QIII', header, 72)
        f.seek(pos * 4096)
        entries = f.read(count * size)
        assert zlib.crc32(entries) == crc
        for i, (kind, suffix) in enumerate([('usr-verity-sig', '-vs'), ('usr-verity', '-v'), ('usr', '')]):
            active = struct.unpack_from('<72s', entries, i * size + 56)[0]
            assert active.decode('utf-16le').rstrip('\0') == 'BengalOS-1' + suffix
            start, end, attrs, name = struct.unpack_from('<QQQ72s', entries, (i + 3) * size + 32)
            assert name.decode('utf-16le').rstrip('\0') == 'BengalOS-2' + suffix
            assert attrs == 1 << 60, (kind, hex(attrs))
            expected = Path(f'source/BengalOS_2.{kind}.raw').read_bytes()
            f.seek(start * 4096)
            assert f.read(len(expected)) == expected
print('PASS all three ARM64 payloads and read-only flags in both GPTs')
PY
