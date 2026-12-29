"""One signed launcher, mod and map transaction. Called under the boot shim's install lock."""
from dataclasses import dataclass
import hashlib
from http.client import HTTPException
import shutil
import time

import boot
from platform_paths import GAME_LIBRARY
import selfupdate as su


CARD = '/'.join(su.CARD_DIR)
MOD = CARD + '/' + su.MOD_CARD_FILE
PACK = CARD + '/lumiose/romfs.manifest'
NATIVE = su.WORK_REL + '/windows-recomp.subsdk9'
SNAPSHOTS = ('lumiose/update-state.json', 'lumiose/config.json', 'lumiose/launcher-code-revision.txt',
             'lumiose/' + GAME_LIBRARY + '.id', CARD + '/lumiose/launcher.json')


def prepared_hash(active):
    return active.get('prepared_download_sha256') or active.get('active_hashes', {}).get('subsdk9')


# The full Windows ZIP can arrive via the native GitHub updater even when the
# signed feed is unreachable. Only reviewed build/version pairs can upgrade an
# existing base install. Never replace a queued relay download or a native mod.
PACKAGED = {'2686fde88879b240b10abfab48d66b862d1b61eabbed55e65c8c81a273f212e7': 0x01050910}


def packaged_upgrade(root):
    try:
        active = su._read_json(root / 'lumiose/update-state.json', {})
        installed = su.active_mod_version(root)
        private_city = (root/'lumiose/city-test.txt').is_file() and su.read_channel(root,lambda *_:None)=='test'
        if installed is None or (active.get('windows_recomp') and not private_city) or su.game_running(root):
            return None
        bundle = root / 'tools/lumiose/prepackaged.subsdk9'
        if not bundle.is_file() or bundle.stat().st_size > su.MOD_SIZE_MAX:
            return None
        digest = su._file_sha(bundle)
        code = PACKAGED.get(digest)
        if private_city:
            from city_league import MOD_SHA, VERSION
            if digest!=MOD_SHA:return None
            code=VERSION
        if not code or code <= installed:
            return None
        if (root / MOD).is_file() and su._file_sha(root / MOD) != active.get('download_hash'):
            return None
        return su.WindowsRecompOffer(bundle, code, digest)
    except (OSError, ValueError):
        return None


@dataclass(frozen=True)
class Cycle:
    code: int
    sha256: str
    native: bool
    release: dict
    changed: bool

    def validate(self, version, download_hash):
        if list(self.code.to_bytes(4, 'big')) != version or download_hash != self.sha256:
            raise su.UpdateError('Prepared mod does not match the selected release')

    def commit(self, root, active):
        """Called after the active code, profile and game library have passed validation."""
        self.validate(active['version'], prepared_hash(active))
        if self.native != (active.get('windows_recomp') is True):
            raise su.UpdateError('Unexpected active mod platform')
        m = self.release
        state = su._state(root)
        rev = m['launcher']['rev']
        su._set_floor(state, m['channel'], m['seq'])
        state.update(applied_seq=m['seq'], version=m['version'], version_code=self.code,
                     launcher_rev=rev, rev=rev, server=m.get('server') or state.get('server', ''))
        su._save_state(root, state)
        su._write_json(root / CARD / 'lumiose/launcher.json', {
            'seq': m['seq'], 'rev': rev, 'version': m['version'], 'version_code': self.code})


def stage(root, state, result, m, raw, signature, timeout, log, may_restart, pinned):
    seq, ch = m['seq'], m['channel']
    work = su._work(root)
    staging = work / 'stage'
    staged = {}

    def defer(reason):
        if pinned:
            raise su.UpdateError(reason)
        result.errors.append(reason)
        log('Release %d deferred. %s' % (seq, reason))
        return result

    if su.game_running(root):
        return defer('The game is running')
    if su._is_blacklisted(state, seq, int(time.time()), ch):
        return defer('This release was rolled back recently')
    runtime = m.get('windows_runtime') if su.WINDOWS else None
    active = su._read_json(root / 'lumiose/update-state.json', {})
    installed = su.active_mod_version(root)
    native = su.WINDOWS and 'windows_recomp' in m
    if (result.managed or active.get('windows_recomp')) and not native:
        return defer('The release has no Windows Recomp target')
    target = m['windows_recomp'] if native else m
    code, mod = target['version_code'], target['mod']
    if not native and code < m['min_version']:
        return defer('The mod is below the minimum version')
    if installed is not None and (installed > code or (native and installed == code and
            (not active.get('windows_recomp') or prepared_hash(active) != mod['sha256']))):
        return defer('Keeping the current or newer mod')
    ready = installed == code and prepared_hash(active) == mod['sha256']
    # Native releases stage under the launcher work directory. Leave any queued
    # legacy card file intact and never import it into the managed install.
    if not native and (root / MOD).is_file():
        su._check_dest(root / MOD, root)
        card_hash = su._file_sha(root / MOD)
        if card_hash not in (mod['sha256'], active.get('download_hash'), prepared_hash(active)):
            return defer('A separate mod download on the card has not been processed yet')

    def approve(kind):
        # Decline before any downloads or journal changes. A restart uses the
        # previous approval for the exact signed bytes that were pinned.
        if pinned or result.approval is None:
            return True
        result.cancelled = True
        try:
            accepted = result.approval(root, m['launcher']['rev'], code, kind)
        except Exception as exc:
            result.fault = 'Could not open the Lumiose update window. ' + str(exc)
            return False
        result.cancelled = not accepted or kind == 'full'
        return not result.cancelled

    if runtime:
        try:
            support = su.support_fingerprint(lambda rel: (root / rel).read_bytes())
        except OSError:
            support = None
        if support != runtime['support_sha256']:
            if not pinned:
                approve('full')
            return defer('The Windows support files differ. Use the full launcher ZIP for this release.')
    bundled = root / 'tools/lumiose/prepackaged.subsdk9'
    local_mod = (native and result.managed and not ready and not pinned and
                 su._matches(bundled, mod['sha256'], mod['size']))
    if not pinned and installed is not None and result.approval is not None:
        previous_rev = su._as_int(state.get('launcher_rev'), su.BUILD_LAUNCHER_REV)
        launcher_changed = m['launcher']['rev'] > previous_rev
        # The full ZIP's Update button was already the user's decision. Reuse its
        # exact signed contents only if nothing else needs downloading or deleting.
        packaged = (local_mod and m['launcher']['rev'] == su.BUILD_LAUNCHER_REV and
                    all(su._matches(root/f['path'],f['sha256'],f['size']) for f in m['launcher']['files']) and
                    not any((root/p).exists() for p in m['launcher'].get('delete',[])) and
                    (not runtime or all(su._matches(root/p,runtime[p]['sha256'],runtime[p]['size'])
                                        for p in su.WINDOWS_RUNTIME)))
        if (launcher_changed or not ready) and not packaged:
            kind = ('launcher' if ready else 'both') if launcher_changed else 'mod'
            if not approve(kind):
                return result

    def ensure(rel, item, *, force=False):
        su._safe_rel(rel)
        dest = root / rel
        su._check_dest(dest, root)
        matches = su._matches(dest, item['sha256'], item['size'])
        if matches and not force:
            return dest
        if pinned:
            raise su.UpdateError('Pending release file changed: ' + rel)
        tmp = staging / rel
        su._check_dest(tmp, root)
        if matches:
            tmp.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(dest, tmp)
        elif rel == NATIVE and local_mod:
            su._check_dest(bundled, root)
            tmp.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(bundled, tmp)
            if not su._matches(tmp, item['sha256'], item['size']):
                raise su.UpdateError('The packaged mod changed while being copied')
        else:
            su._download(m['obj_base'], item['sha256'], item['size'], tmp, timeout)
        staged[rel] = tmp
        return tmp

    marker = None
    try:
        for item in m['launcher']['files']:
            rel = item['path']
            path = ensure(rel, item)
            if rel in staged:
                compile(path.read_bytes(), rel, 'exec', dont_inherit=True)
        if runtime:
            # Fixed destinations only. Keep the compatibility import library in sync
            # without downloading an identical object twice.
            for rel in su.WINDOWS_RUNTIME:
                path = ensure(rel, runtime[rel])
                if rel == 'build/lasrecomp.dll.a':
                    alias = 'lasrecomp.dll.a'
                    item = runtime[rel]
                    su._check_dest(root / alias, root)
                    if not su._matches(root / alias, item['sha256'], item['size']):
                        if pinned:
                            raise su.UpdateError('Pending Windows import library changed')
                        tmp = staging / alias
                        su._check_dest(tmp, root)
                        tmp.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copyfile(path, tmp)
                        staged[alias] = tmp
        deletes = [p for p in m['launcher'].get('delete', []) if (root / p).exists()]
        restart = bool(staged or deletes)
        if restart and (pinned or not may_restart):
            return defer('Launcher files changed during restart')
        if not ready:
            ensure(NATIVE if native else MOD, mod)
        pack = m.get('pack') if not native else None
        if pack:
            count = len(staged)
            for item in pack['files']:
                ensure(CARD + '/lumiose/romfs/' + item['path'], item)
            # The game treats presence of the marker as proof the whole pack is ready.
            info = {'sha256': pack['manifest_sha256'], 'size': pack['manifest_size']}
            path = ensure(PACK, info, force=len(staged) != count)
            listed = sorted((f['path'], f['size'], f['sha256']) for f in pack['files'])
            if sorted(su.parse_pack_manifest(path.read_bytes())) != listed:
                raise su.UpdateError('Pack manifest disagrees with the release')
            if PACK in staged:
                marker = PACK
        if not pinned and (staged or deletes or not ready or state.get('applied_seq') != seq):
            record = dict(seq=seq, channel=ch, attempts=0, previous_state=state,
                          previous_seq=state.get('applied_seq', 0), cycle_sha256=hashlib.sha256(raw).hexdigest())
            for name, data in ((su.MANIFEST_NAME, raw), (su.SIGNATURE_NAME, signature)):
                su._check_dest(work / name, root)
                su._write_bytes(work / name, data)
            snapshots = SNAPSHOTS
            if su.GAME_EXE in staged and installed is not None:
                # The new runtime can require a different game library ID. A
                # subsequent rollback must restore the old code and ID together.
                snapshots += ('extracted/' + GAME_LIBRARY, 'extracted/' + GAME_LIBRARY + '.id')
            try:
                su._apply_launcher(root, seq, staged, deletes, pending_record=record,
                                   snapshots=snapshots, pack_marker=marker)
            except Exception:
                boot.finish_journal(root)
                raise
            log('Staged launcher and mod for release %d. Waiting for startup verification.' % seq)
    except (OSError, HTTPException, su.UpdateError, SyntaxError) as exc:
        if (work / 'journal.json').exists():
            raise su.UpdateError('Release restoration is incomplete') from exc
        return defer(str(exc))
    finally:
        shutil.rmtree(staging, ignore_errors=True)

    result.online, result.seq, result.version, result.version_code = True, seq, m['version'], code
    result.notes = m['_notes']
    result.server = m.get('server') or result.server
    result.restart = restart
    result.mod_ready = not native and not ready
    if native and not ready:
        result.windows_recomp = su.WindowsRecompOffer(root / NATIVE, code, mod['sha256'])
    result.cycle = Cycle(code, mod['sha256'], native, m, pinned or boot.has_pending(root))
    return result
