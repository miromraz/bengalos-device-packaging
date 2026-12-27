#!/bin/bash
# Run inside an unprivileged build container. Only a disposable file is targeted.
set -euo pipefail
export LC_ALL=C.UTF-8
overrides=$(realpath "$(dirname "$0")/../updates")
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

# Recreate the counted A52 setup without touching the actual boot partition.
# Version 1 has a historical build-host suffix. Version 2 has one attempt.
mkdir efi
printf 'legacy\n' >efi/BengalOS_1_x86-64.efi
printf 'December\n' >efi/a52qreview27_2+1.efi
printf 'fallback\n' >efi/a52qreview27_9.efi
printf 'other\n' >efi/a52qreview28_8+1.efi
uki=$profiles/image-immutable/mkosi.extra/usr/lib/sysupdate.d/20-uki.transfer
sed -e 's/^Type=url-file$/Type=regular-file/' -e "s|^Path=https://.*|Path=$work/source/|" \
    -e "s|^Path=/EFI/Linux$|Path=$work/efi|" -e '/^PathRelativeTo=boot$/d' \
    -e 's/%M/BengalOS/g;s/%a/arm64/g;s/\.efi\.xz$/.efi/;s/^ProtectVersion=%A$/ProtectVersion=1/' \
    "$uki" >defs/20-uki.transfer
grep -Fxq "Path=$work/efi" defs/20-uki.transfer
grep -Fxq "Path=$work/source/" defs/20-uki.transfer
test "$(grep -c '^Path=' defs/20-uki.transfer)" -eq 2
if grep -q '^PathRelativeTo=' defs/20-uki.transfer;then exit 1;fi
new_uki=$profiles/device-a52q/mkosi.extra/usr/lib/sysupdate.d/20-uki.transfer
grep -Fqx '             %M_@v_%a+@l-@d.efi \' "$new_uki"
grep -Fv '%M_@v_%a+@l-@d.efi' "$new_uki" |cmp - "$uki"
for d in defs/*.transfer;do
    sed -i '/^ProtectVersion=1$/aProtectVersion=2' "$d"
    sed -i 's/^PartitionFlags=0x1000000000000000$/PartitionFlags=0/' "$d"
done
for kind in usr-verity-sig.raw usr-verity.raw usr.raw efi;do
    printf 'synthetic %s\n' "$kind" >"source/BengalOS_3.$kind"
done
python3 -BE - "$overrides" "$new_uki" <<'PY'
import hashlib
import json
from pathlib import Path
import subprocess as sp
import sys

defs = Path('defs').resolve()
command = ['/usr/lib/systemd/systemd-sysupdate', '--no-pager', f'--definitions={defs}']
def info(*args):
    return json.loads(sp.check_output([*command, '--offline', '--json=short', 'list', *args]))

assert set(info()['all']) == {'1', '1_x86-64', '2'}
assert info('2')['incomplete'] and not info('1_x86-64')['protected']
for path in defs.glob('*.transfer'):
    folder = defs/(path.name+'.d')
    folder.mkdir()
    name = '90-a52q-uki.conf' if path.stem == '20-uki' else '90-a52q-readonly.conf'
    data = (Path(sys.argv[1])/name).read_text()
    (folder/name).write_text(data.replace('%M','BengalOS').replace('%a','arm64'))

def check(tries):
    assert info()['all'] == ['2', '1']
    for version, name in [('1', 'BengalOS_1_x86-64.efi'), ('2', 'a52qreview27_2'+tries+'.efi')]:
        row = info(version)
        assert row['installed'] and row['protected'] and not row['incomplete'] and not row['partial']
        assert len(row['contents']) == 4 and Path(row['contents'][-1]['path']).name == name

check('+1')
ready = Path('efi/a52qreview27_2+1.efi')
spent = Path('efi/a52qreview27_2+0-1.efi')
ready.rename(spent)
check('+0-1')
spent.rename(ready)
def snapshot():
    with open('test.raw', 'rb') as f:
        return hashlib.file_digest(f, 'sha256').digest(), {p.name:p.read_bytes() for p in Path('efi').iterdir()}

before = snapshot()
assert sp.run([*command,'update','3'],capture_output=True).returncode
assert snapshot() == before
check('+1')
# Only the disposable older version is now replaceable.
for path in defs.glob('*.transfer'):
    path.write_text(path.read_text().replace('ProtectVersion=1\n',''))
sp.run([*command,'update','3'], check=True)
row = info('3')
assert not row['incomplete'] and row['installed']
assert all(p['ptflags'] == 1 << 60 and p['ro'] for p in row['contents'][:3])
assert Path(row['contents'][-1]['path']).name == 'BengalOS_3_arm64+3.efi'
for p, data in before[1].items():
    if p.startswith('a52q'):
        assert Path('efi',p).read_bytes() == data
# After one attempt the architecture must not become part of the version.
pending = Path('efi/BengalOS_3_arm64+3.efi')
for suffix in ['+2-1', '+0-3', '']:
    path = Path('efi/BengalOS_3_arm64'+suffix+'.efi')
    pending.rename(path)
    assert info()['all'] == ['3','2'] and not info('3')['incomplete']
    path.rename(pending)
# Now evaluate the generated profile itself with the historical rules removed.
# Reuse the same disposable source and target paths from the initial fixture.
uki = defs/'20-uki.transfer'
body = Path(sys.argv[2]).read_text().split('MatchPattern=%M_@v_%a+@l.efi',1)
assert len(body) == 2
prefix = uki.read_text().split('MatchPattern=BengalOS_@v_arm64+@l.efi',1)[0]
uki.write_text(prefix+'MatchPattern=BengalOS_@v_arm64+@l.efi'+
               body[1].replace('%M','BengalOS').replace('%a','arm64'))
(defs/'20-uki.transfer.d/90-a52q-uki.conf').unlink()
for suffix in ['+2-1', '+0-3', '']:
    path = Path('efi/BengalOS_3_arm64'+suffix+'.efi')
    pending.rename(path)
    assert info()['all'] == ['3','2'] and not info('3')['incomplete']
    path.rename(pending)
print('PASS corrected release names, protection, counted images and new ARM64 target')
PY
