"""Local signed release integration tests. No production site or signing credentials."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import boot
import release_cycle as rc
import selfupdate as su
from test_selfupdate import Recording, Site, TEST_N_HEX, install_tree, release

HELPER = 'tools/lumiose/helper.py'
PACK_FILE = 'field/model/lumiose_custom/a.bntx'
CODE = 0x01050910


class ReleaseCycleTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = install_tree(Path(tmp.name) / 'installed')
        self.site = Site(Path(tmp.name) / 'site')
        self.addCleanup(self.site.close)
        self.mod = self.root / rc.MOD
        self.helper = self.root / HELPER
        self.active = self.root / 'lumiose/update-state.json'
        self.state = dict(version=[1, 5, 9, 15], active_hashes={'subsdk9': 'a' * 64})
        su._write_json(self.active, self.state)
        self.m = release(self.site, seq=7, version_code=CODE, launcher_files={HELPER: b'new = True\n'},
                         pack_files={PACK_FILE: b'new pack'})

    def update(self, **kw):
        return su.run(self.root, base=self.site.base, n=TEST_N_HEX, coordinated=True,
                      log=lambda *_: None, timeout=3, **kw)

    def test_one_manifest_one_download_then_offline_commit(self):
        result = self.update()
        self.assertTrue(result.restart)
        self.assertEqual(self.helper.read_bytes(), b'new = True\n')
        self.assertEqual(su._file_sha(self.mod), self.m['mod']['sha256'])
        self.assertTrue((self.root / rc.PACK).is_file())
        self.assertNotIn('applied_seq', su._state(self.root))
        before = list(Recording.requests)
        release(self.site, seq=8, version_code=CODE + 1, mod=b'other release')
        with patch.object(su, '_open', side_effect=AssertionError('unexpected network')):
            resume = self.update(may_restart=False)
        self.assertFalse(resume.restart)
        self.assertEqual(resume.seq, 7)
        self.assertEqual(before, Recording.requests)
        self.assertEqual(len(before), len(set(before)))
        with self.assertRaises(su.UpdateError):
            resume.cycle.commit(self.root, self.state)
        self.assertNotIn('applied_seq', su._state(self.root))
        state = dict(version=list(CODE.to_bytes(4, 'big')), active_hashes={'subsdk9': self.m['mod']['sha256']})
        resume.cycle.commit(self.root, state)
        self.assertEqual(su._state(self.root)['floors'], {'live': 7})
        self.assertEqual(su._read_json(self.root / rc.CARD / 'lumiose/launcher.json')['rev'], 2)
        boot.mark_healthy(self.root)
        self.assertFalse(boot.has_pending(self.root))

    def test_broken_mod_and_missing_pack_leave_everything_unchanged(self):
        obj = self.site.dir / 'obj' / self.m['mod']['sha256']
        good = obj.read_bytes()
        obj.write_bytes(b'wrong')
        self.assertTrue(self.update().errors)
        self.assertEqual(self.helper.read_bytes(), b'# old helper\n')
        obj.write_bytes(good)
        (self.site.dir / 'obj' / self.m['pack']['files'][0]['sha256']).unlink()
        self.assertTrue(self.update().errors)
        self.assertEqual(self.helper.read_bytes(), b'# old helper\n')
        self.assertFalse(self.mod.exists())
        self.assertFalse(boot.has_pending(self.root))

    def test_interrupted_apply_restores_old_set_and_pack_marker(self):
        marker = self.root / rc.PACK
        su._write_bytes(marker, b'old pack')
        real = su._apply_launcher
        with patch.object(su, '_apply_launcher', side_effect=lambda *a, **k: real(*a, **k, fail_after=2)):
            self.assertTrue(self.update().errors)
        self.assertEqual(self.helper.read_bytes(), b'# old helper\n')
        self.assertFalse(self.mod.exists())
        self.assertEqual(marker.read_bytes(), b'old pack')
        self.assertFalse(boot.has_pending(self.root))

    def test_bad_candidate_rolls_back_launcher_mod_pack_server_and_pointer(self):
        original = b'{"server":"previous"}'
        config = self.root / 'lumiose/config.json'
        su._write_bytes(config, original)
        self.assertTrue(self.update().restart)
        su._write_bytes(config, b'{}')
        su._write_json(self.active, {'version': [1, 5, 9, 16]})
        self.mod.write_bytes(b'tampered')
        self.assertTrue(self.update(may_restart=False).fault)
        self.assertTrue(boot.rollback(self.root, 'candidate failed'))
        self.assertEqual(config.read_bytes(), original)
        self.assertEqual(su._read_json(self.active), self.state)
        self.assertFalse(self.mod.exists())
        self.assertFalse((self.root / rc.PACK).exists())
        self.assertEqual(self.helper.read_bytes(), b'# old helper\n')
        self.assertFalse(self.update().restart)
        self.assertFalse(self.mod.exists())

    def test_replaced_pin_rejected(self):
        self.assertTrue(self.update().restart)
        (su._work(self.root) / su.MANIFEST_NAME).write_bytes(b'{}')
        self.assertTrue(self.update(may_restart=False).fault)

    def test_mod_only_does_not_restart_or_downgrade(self):
        release(self.site, seq=8, version_code=CODE)
        result = self.update()
        self.assertFalse(result.restart)
        self.assertTrue(result.mod_ready)
        self.assertTrue(boot.has_pending(self.root))
        boot.rollback(self.root, 'test')
        release(self.site, seq=9, version_code=CODE - 2, launcher_files={HELPER: b'new=True'})
        self.assertTrue(self.update().errors)
        self.assertFalse(self.mod.exists())
        self.assertEqual(self.helper.read_bytes(), b'# old helper\n')

    def test_queued_card_download_is_kept(self):
        su._write_bytes(self.mod, b'unprocessed relay mod')
        self.assertTrue(self.update().errors)
        self.assertEqual(self.mod.read_bytes(), b'unprocessed relay mod')
        self.assertEqual(self.helper.read_bytes(), b'# old helper\n')

    def test_windows_native_never_applies_base_pack(self):
        extra = b'Windows Recomp'
        self.m['windows_recomp'] = dict(version_code=CODE, mod=dict(
            file='subsdk9', sha256=self.site.obj(extra), size=len(extra)))
        self.site.publish(self.m)
        with patch.object(su, 'WINDOWS', True):
            self.assertTrue(self.update().restart)
            res = self.update(may_restart=False)
            self.assertEqual(res.windows_recomp.path.read_bytes(), extra)
            self.assertFalse(self.mod.exists())
            self.assertFalse((self.root / rc.PACK).exists())

    def test_full_zip_uses_only_reviewed_newer_bundles(self):
        bundle = self.root / 'tools/lumiose/prepackaged.subsdk9'
        bundle.write_bytes(b'reviewed')
        self.assertIsNone(rc.packaged_upgrade(self.root))
        with patch.dict(rc.PACKAGED, {su._file_sha(bundle): CODE}):
            self.assertEqual(rc.packaged_upgrade(self.root).path, bundle)
            su._write_json(self.active, dict(self.state, version=[1, 5, 9, 16]))
            self.assertIsNone(rc.packaged_upgrade(self.root))
            su._write_json(self.active, dict(self.state, windows_recomp=True))
            self.assertIsNone(rc.packaged_upgrade(self.root))

    def runtime_release(self):
        for name in su.RUNTIME_SUPPORT:
            su._write_bytes(self.root / name, name.encode())
        runtime = dict(support_sha256=su.support_fingerprint(lambda name: name.encode()))
        for name in su.WINDOWS_RUNTIME:
            data = b'MZ--lumiose-game-library-id\0' + name.encode()
            runtime[name] = dict(sha256=self.site.obj(data), size=len(data))
            su._write_bytes(self.root / name, b'old')
        self.m.update(lumiose_release=2, windows_runtime=runtime)
        self.site.publish(self.m)

    @patch.object(su, 'WINDOWS', True)
    def test_runtime_and_mod_share_restart_and_rollback(self):
        self.runtime_release()
        game = self.root / 'extracted' / rc.GAME_LIBRARY
        su._write_bytes(game, b'old game code')
        self.assertTrue(self.update().restart)
        su._write_bytes(game, b'rebuilt game code')
        before = list(Recording.requests)
        self.assertTrue(self.update(may_restart=False).verified)
        self.assertEqual(before, Recording.requests)
        self.assertEqual((self.root / 'lasrecomp.dll.a').read_bytes(),
                         (self.root / 'build/lasrecomp.dll.a').read_bytes())
        self.assertTrue(self.mod.exists())
        self.assertTrue(boot.rollback(self.root, 'runtime failure'))
        self.assertEqual(game.read_bytes(), b'old game code')
        self.assertFalse(self.mod.exists())
        self.assertFalse((self.root / 'lasrecomp.dll.a').exists())
        for name in su.WINDOWS_RUNTIME:
            self.assertEqual((self.root / name).read_bytes(), b'old')

    @patch.object(su, 'WINDOWS', True)
    def test_runtime_refuses_wrong_support_and_arbitrary_file_names(self):
        self.runtime_release()
        (self.root / 'SDL3.dll').write_bytes(b'incompatible')
        self.assertTrue(self.update().errors)
        self.assertFalse(self.mod.exists())
        self.assertFalse(boot.has_pending(self.root))
        self.m['windows_runtime']['other.exe'] = self.m['windows_runtime']['lasrecomp.exe']
        self.site.publish(self.m)
        self.assertTrue(self.update().fault)
        self.assertFalse((self.root / 'other.exe').exists())
        self.m['lumiose_release'] = 1
        self.site.publish(self.m)
        self.assertTrue(self.update().fault)


if __name__ == '__main__':
    unittest.main()
