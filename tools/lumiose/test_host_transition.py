"""Bridge from the final two-stage Windows launcher to the signed release cycle."""
import hashlib
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import boot
import launcher_app as app
import selfupdate as su


class LegacyTransition(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.work = self.root / '_update'
        self.work.mkdir()
        self.marker = self.root / '_updated.txt'
        self.marker.write_bytes(app.LAUNCHER_VERSION.encode())
        self.lock = self.root / '_update.lock'
        self.lock.touch()
        self.plan = self.work / 'committed.txt'
        self.plan.write_bytes(b'1\tlasrecomp.exe\n0\ttools\\lumiose\\update_prompt.py\n')
        self.archive = self.work / 'ZA-Recomp-windows.zip'
        self.archive.write_bytes(b'example downloaded program')
        for rel in ['save/fixture', 'unrelated.old', '_update/backup/lasrecomp.exe']:
            file = self.root / rel
            file.parent.mkdir(exist_ok=True, parents=True)
            file.write_bytes(b'keep')
        installer = dict(tag=app.LAUNCHER_VERSION, size=self.archive.stat().st_size,
                         sha256=hashlib.sha256(self.archive.read_bytes()).hexdigest())
        self.cycle = SimpleNamespace(changed=False, release={'windows_installer': installer})
        self.release = su.Result(online=True, cycle=self.cycle)
        self.enterContext(patch.object(su, '_open', side_effect=AssertionError('unexpected update poll')))
        self.enterContext(patch.object(app, 'log_event'))

    def cleanup(self, *, remove=False):
        app.finish_legacy_transition(self.root, self.release)
        self.assertEqual(self.marker.exists(), not remove)
        self.assertEqual(self.archive.exists(), not remove)
        self.assertTrue(self.plan.exists())
        for rel in ['save/fixture', 'unrelated.old', '_update/backup/lasrecomp.exe']:
            self.assertEqual((self.root / rel).read_bytes(), b'keep')

    def test_retire_only_confirmed_download_and_marker_once(self):
        app.check_legacy_transition(self.root)
        self.cleanup(remove=True)
        self.cleanup(remove=True)

    def test_interrupted_native_transfer_blocks_and_preserves_both_journals(self):
        (self.work / 'pending.txt').touch()
        with self.assertRaises(boot.PlayerError):
            app.check_legacy_transition(self.root)
        self.cleanup()
        self.assertTrue((self.work / 'pending.txt').exists())

    def test_pending_signed_release_or_failed_start_retains_download(self):
        with patch.object(boot, 'has_pending', return_value=True):
            self.cleanup()
        self.cycle.changed = True
        self.cleanup()
        self.cycle.changed = False
        self.release.online = False
        self.cleanup()
        self.release.online = True
        self.release.errors.append('interrupted')
        self.cleanup()

    def test_mismatched_payload_not_deleted(self):
        self.archive.write_bytes(b'x' * self.archive.stat().st_size)
        self.cleanup()

    def test_no_unrelated_release_or_unknown_backup(self):
        self.marker.write_bytes(b'v0.1.38.5')
        self.cleanup()
        self.marker.write_bytes(app.LAUNCHER_VERSION.encode())
        self.plan.write_bytes(b'1\tother.exe\n')
        self.cleanup()

    def test_reparse_point_or_missing_lock(self):
        with patch.object(su, '_is_link', side_effect=lambda p: p == self.work):
            self.cleanup()
        self.lock.unlink()
        self.cleanup()
