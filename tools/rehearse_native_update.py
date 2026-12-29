"""Offline Windows .6 -> .7 handoff test. No installed game or player directory.

The real v0.1.38.6 updater installs a locally supplied ZIP in a fresh sandbox.
The only changed payload entry in that *test copy* is entry.py. It records
the inherited old host marker and the new version instead of launching a game.
Do not supply unreviewed executables. Source ZIPs are never changed.
"""
import argparse
import hashlib
import os
from pathlib import Path, PurePosixPath
import subprocess
import sys
import tempfile
import time
import zipfile

from stamp_windows_host import BASE_ZIP, NEW_EXE, OLD, NEW, sha, require, verify_source

WITNESS = b"""from pathlib import Path
import os
root=Path(__file__).resolve().parents[2]
with (root/'witness.txt').open('a') as stream:
    stream.write(os.environ.get('LUMIOSE_ENTRY_ACTIVE','missing')+' '+(root/'_updated.txt').read_text()+'\\n')
"""
EXE = 'ZA Recomp/lasrecomp.exe'
ENTRY = 'ZA Recomp/tools/lumiose/entry.py'


def digest(file):
    with file.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def fixture(old, candidate, target):
    with zipfile.ZipFile(old) as base, zipfile.ZipFile(candidate) as new:
        require(sha(new.read(EXE)) == NEW_EXE, 'unexpected .7 host')
        require(ENTRY in new.namelist(), 'missing entry')
        for executable in ('Lumiose Online.exe', 'python/python.exe'):
            name = 'ZA Recomp/' + executable
            require(new.read(name) == base.read(name), 'wrong wrapper or Python executable')
        require(len(new.namelist()) == len(set(n.casefold() for n in new.namelist())), 'duplicate ZIP entry')
        with zipfile.ZipFile(target, 'w') as out:
            for entry in new.infolist():
                n = entry.filename
                q = PurePosixPath(n)
                require(n.startswith('ZA Recomp/') and '..' not in q.parts and ':' not in n and '\\' not in n,
                        'unexpected ZIP path')
                require(q.parts[1].lower() not in ('save', 'extracted', 'profiles', 'mods', 'cache'), 'unwanted package data')
                out.writestr(entry, WITNESS if n == ENTRY else new.read(entry), compresslevel=1)
        base.extractall(target.parent)
        return len(new.infolist())


def handoff(sample, base, candidate):
    archive = sample/'local-fixture.zip'
    count = fixture(base, candidate, archive)
    root = sample/'ZA Recomp'
    placeholder = root/'save/fixture.txt'
    placeholder.parent.mkdir()
    placeholder.write_bytes(b'local save placeholder')
    (root/'extracted').mkdir()
    local = sample/'isolated'
    local.mkdir()
    env = {k:v for k,v in os.environ.items() if not k.startswith(('LARECOMP','LUMIOSE','PYTHON'))}
    env.update(LOCALAPPDATA=str(local), APPDATA=str(local), LARECOMP_DATA_ROOT=str(root),
               LUMIOSE_ENTRY_ACTIVE=OLD.decode(), LARECOMP_HIDDEN='1', LARECOMP_FORCE_LAUNCHER='1',
               LUMIOSE_TEST_MODULE=str(root/'lumiose/subsdk9'),
               LARECOMP_UPDATE_TAGS=NEW.decode(), LARECOMP_UPDATE_AUTO='1', LARECOMP_UPDATE_ZIP=str(archive),
               LARECOMP_UPDATE_SIZE=str(archive.stat().st_size), LARECOMP_WINDOW='1280x720')
    command = [str(root/'lasrecomp.exe'), str(root/'extracted')]
    print('Testing', count, 'ZIP entries in the .6 updater through a local fixture.', flush=True)
    with (sample/'legacy.log').open('wb') as log:
        subprocess.run(command,cwd=root,env=env,stdout=log,stderr=log,creationflags=subprocess.CREATE_NO_WINDOW,
                       check=True,timeout=900)
    witness = root/'witness.txt'
    for _ in range(200):
        if witness.is_file() and witness.stat().st_size:
            break
        time.sleep(.1)
    expected = OLD.decode()+' '+NEW.decode()
    require(witness.read_text().splitlines()==[expected], 'expected a single managed entry')
    require(digest(root/'lasrecomp.exe') == NEW_EXE, 'wrong installed runtime')
    plan = root/'_update/committed.txt'
    require(not (root/'_update/pending.txt').exists() and plan.is_file(), 'ZIP installation not committed')
    require(len(plan.read_bytes().splitlines())==count, 'incomplete install plan')
    require(placeholder.read_bytes()==b'local save placeholder', 'save placeholder changed')
    print('PASS .6 updater, .7 native restart, real Lumiose Online.exe, Python entry witness.')

    # A matching marker must reach the normal start screen. Offer a deliberately
    # newer local test tag to detect any accidental second version poll.
    env.update(LUMIOSE_ENTRY_ACTIVE=NEW.decode(), LARECOMP_NO_UPDATE_CHECK='1', LARECOMP_UPDATE_TAGS='v0.1.38.8')
    env.pop('LARECOMP_UPDATE_AUTO')
    output = sample/'managed.log'
    with output.open('wb') as log:
        with subprocess.Popen(command,cwd=root,env=env,stdout=log,stderr=log,creationflags=subprocess.CREATE_NO_WINDOW) as proc:
            try:
                for _ in range(200):
                    if b'[system] ZA Recomp '+NEW in output.read_bytes() or proc.poll() is not None:
                        break
                    time.sleep(.1)
                time.sleep(2)
                require(proc.poll() is None, 'managed launcher exited or redirected unexpectedly')
            finally:
                if proc.poll() is None:
                    proc.terminate()
    check = output.read_bytes()
    require(b'[system] ZA Recomp '+NEW in check, 'wrong native version')
    require(b'update available' not in check and b'[update]' not in check, 'unexpected second native update')
    require(witness.read_text().splitlines()==[expected], 'second redirect')
    require((root/'_updated.txt').is_file() and plan.is_file(), 'native cleanup ran during a managed start')
    print('PASS matching .7 marker and no second native poll or wrapper redirect.')

    # A simulated successful release supplies the test copy's exact digest.
    from types import SimpleNamespace
    sys.path.insert(0, str(Path(__file__).resolve().parent/'lumiose'))
    import launcher_app as app
    installer = dict(tag=NEW.decode(),size=archive.stat().st_size,sha256=digest(archive))
    release = SimpleNamespace(verified=True,errors=[],cycle=SimpleNamespace(changed=False,release={'windows_installer':installer}))
    app.finish_legacy_transition(root,release)
    require(not (root/'_updated.txt').exists() and not (root/'_update/ZA-Recomp-windows.zip').exists(), 'cleanup failed')
    require(plan.exists() and (root/'_update/backup/lasrecomp.exe').is_file(), 'unexpected backup change')
    require(placeholder.read_bytes()==b'local save placeholder', 'changed save after cleanup')
    print('PASS verified cleanup retained the backup, commit plan and synthetic save.')


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--base',type=Path,required=True)
    ap.add_argument('--candidate',type=Path,required=True)
    ap.add_argument('--sha256',required=True,help='SHA-256 of the complete reviewed candidate')
    ap.add_argument('--scratch',type=Path,help='Parent for a new disposable, isolated installation')
    a = ap.parse_args()
    require(os.name=='nt','Windows required')
    verify_source()
    require(digest(a.base)==BASE_ZIP,'unexpected .6 ZIP')
    require(digest(a.candidate)==a.sha256,'unexpected release candidate')
    with tempfile.TemporaryDirectory(prefix='native-bridge-',dir=a.scratch) as folder:
        handoff(Path(folder).resolve(),a.base,a.candidate)


if __name__=='__main__':
    main()
