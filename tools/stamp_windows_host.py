"""Stamp the two public version strings in the *unsigned* approved .6 Windows host.

This one-time release change is needed because the legacy built-in updater
inherits LUMIOSE_ENTRY_ACTIVE during relaunch. The new executable and Python
entry marker must agree, and both must be newer than the .6 marker. No change
to the imported symbols or machine code. This is not a source compilation.
"""
from pathlib import Path
import argparse
import hashlib
import re
import struct
import tempfile
import zipfile

OLD = b'v0.1.38.6'
NEW = b'v0.1.38.7'
BASE_ZIP = 'b2968ce6390fcf4389794a5a127dbfa03450f1e33e7f7e707e9ccfe0a3f3725c'
BASE_EXE = '4a027167ef39d20910cb686c180bfe2f42e5683d7dfdf38bfaf609cb31a69302'
NEW_EXE = 'e90ecdb0d024903d1d21535fa61155200215ee6d899fe27138d260abce3474df'
IMPORT_LIB = '7afd47e8e2c962dc2e7068e1efcce61099baea1302c84f7ffb5ec8f936f71bab'
# Both are NUL-terminated strings in .rdata. The latter is the curl user agent.
SITES = (0x402BB4, 0x4054EF)
ROOT = Path(__file__).resolve().parents[1]


def require(ok, description):
    if not ok:
        raise ValueError(description)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def verify_source():
    launcher = (ROOT/'tools/lumiose/launcher_app.py').read_bytes()
    native = (ROOT/'runtime/ui/launcher.mm').read_bytes()
    require(re.findall(rb"(?m)^LAUNCHER_VERSION = '([^']+)'", launcher) == [NEW], 'entry marker mismatch')
    require(re.findall(rb'(?m)^#define LARECOMP_VERSION "([^"]+)"', native) == [NEW], 'host source mismatch')


def stamp(data):
    require(sha(data) == BASE_EXE and len(data) == 24459264, 'unknown native host')
    pe = struct.unpack_from('<I', data, 60)[0]
    require(data[:2] == b'MZ' and data[pe:pe+6] == b'PE\0\0\x64\x86', 'expected a Windows x64 executable')
    optional = pe + 24
    require(struct.unpack_from('<H', data, optional)[0] == 0x20B, 'expected PE32+')
    require(struct.unpack_from('<II', data, optional+112+4*8) == (0,0), 'signed input refused')
    require(struct.unpack_from('<I', data, optional+64)[0] == 0, 'unexpected PE checksum')
    sections = optional + struct.unpack_from('<H', data, pe+20)[0]
    count = struct.unpack_from('<H', data, pe+6)[0]
    fields = [struct.unpack_from('<8s8xII12xI', data, sections+40*i) for i in range(count)]
    size, loc, flags = next((s,o,f) for n,s,o,f in fields if n == b'.rdata\0\0')
    require(not flags & 0x20000000 and flags & 0x40000000, 'expected data, not executable instructions')
    require(data.count(OLD) == len(SITES) and NEW not in data, 'version count mismatch')
    require(data[SITES[1]-10:SITES[1]] == b'LASRecomp/', 'user agent mismatch')
    out = bytearray(data)
    for offset in SITES:
        require(loc <= offset < loc+size-len(OLD) and data[offset:offset+10] == OLD+b'\0', 'unexpected version field')
        out[offset+8] = NEW[-1]
    require(sha(out) == NEW_EXE and out.count(NEW) == 2 and OLD not in out, 'version check failed')
    return bytes(out)


def build(source, dest):
    verify_source()
    with source.open('rb') as stream:
        require(hashlib.file_digest(stream, 'sha256').hexdigest() == BASE_ZIP, 'wrong source ZIP')
    require(not dest.exists(), 'use a fresh output directory')
    with zipfile.ZipFile(source) as z:
        exe = stamp(z.read('ZA Recomp/lasrecomp.exe'))
        lib = z.read('ZA Recomp/build/lasrecomp.dll.a')
        require(sha(lib) == IMPORT_LIB and lib == z.read('ZA Recomp/lasrecomp.dll.a'), 'import library mismatch')
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        out = Path(tmp)/'host'
        (out/'build').mkdir(parents=True)
        for path, data in [('lasrecomp.exe', exe), ('build/lasrecomp.dll.a', lib), ('lasrecomp.dll.a', lib)]:
            (out/path).write_bytes(data)
            require((out/path).read_bytes() == data, 'failed output verification')
        out.rename(dest)
    print('Version-only release stamp', NEW.decode(), NEW_EXE)
    print('Unchanged import library', IMPORT_LIB)


if __name__ == '__main__':
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--base', type=Path, required=True)
    ap.add_argument('--out', type=Path, required=True)
    args = ap.parse_args()
    build(args.base, args.out)
