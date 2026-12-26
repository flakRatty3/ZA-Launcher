import hashlib,json,os,tempfile,unittest
from pathlib import Path
from unittest.mock import Mock, patch
import city_league as city, release_cycle, league_assets

class City(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name).resolve()
        self.tools=self.root/'tools/lumiose'
        self.tools.mkdir(parents=True)
        self.folder=self.root/'lumiose'
        self.folder.mkdir()
        self.bundle=self.tools/'prepackaged.subsdk9'
        self.bundle.write_bytes(b'staging')
        self.state=self.folder/'update-state.json'
        self.state.write_text(json.dumps(dict(version=[1,5,9,19])))
        self.source=self.root/'cache'
        f=self.source/city.TEAM
        f.parent.mkdir(parents=True)
        f.write_bytes(b'unscaled')
        (self.source/'sign.bin').write_bytes(b'garden')
        self.files={city.TEAM:(8,league_assets.digest(b'unscaled')),
                    'sign.bin':(6,league_assets.digest(b'garden'))}
        self.overlay=self.root/'mods'/city.NAME
        self.team=self.overlay/'romfs'/city.TEAM
        self.sign=self.overlay/'romfs/sign.bin'
    def test_bundle_exclusively_for_private_channel(self):
        with patch.object(city,'MOD_SHA',hashlib.sha256(b'staging').hexdigest()):
            self.assertIsNone(release_cycle.packaged_upgrade(self.root))
            (self.folder/'city-test.txt').touch()
            self.assertIsNone(release_cycle.packaged_upgrade(self.root))
            (self.folder/'channel.txt').write_text('test\n')
            self.assertEqual(release_cycle.packaged_upgrade(self.root).version_code,0x01050914)
            self.state.write_text(json.dumps(dict(version=[1,5,9,20])))
            self.assertIsNone(release_cycle.packaged_upgrade(self.root))
            self.state.write_text(json.dumps(dict(version=[1,5,9,19],windows_recomp=True)))
            self.assertEqual(release_cycle.packaged_upgrade(self.root).version_code,city.VERSION)
            self.bundle.write_bytes(b'different')
            self.assertIsNone(release_cycle.packaged_upgrade(self.root))
    def test_bundle_hash_required(self):
        with self.assertRaises(RuntimeError):city.check_files(self.root)
    def layer(self,level=20):
        data=b'rescaled' if level==20 else (bytes([level])*8 if level else None)
        with patch.object(city,'check_files'),\
             patch.object(league_assets,'prepare_with_manifest',return_value=(self.source,self.files)),\
             patch.object(city,'table',return_value=(level,data)):
            return city.layer(self.root,self.root,os.environ)
    def test_rebuild_and_missing_party_clear_stale_layer(self):
        self.assertEqual(self.layer(),20)
        f=self.root/'mods'/city.NAME/'romfs'/city.TEAM
        self.assertEqual(f.read_bytes(),b'rescaled')
        self.assertEqual((self.source/city.TEAM).read_bytes(),b'unscaled')
        self.assertEqual(self.layer(30),30)
        self.assertEqual(f.read_bytes(),bytes([30])*8)
        self.assertIsNone(self.layer(None))
        self.assertFalse(f.exists())
    def test_unchanged_does_not_stage_or_write_anything(self):
        self.layer()
        with patch.object(city.tempfile,'TemporaryDirectory',side_effect=AssertionError),\
             patch.object(Path,'write_bytes',side_effect=AssertionError):
            self.assertEqual(self.layer(),20)
    def test_changed_party_replaces_just_the_team(self):
        self.layer()
        os.utime(self.sign,(1200000000,1200000000))
        before=self.sign.stat()
        self.layer(35)
        self.assertEqual(self.team.read_bytes(),bytes([35])*8)
        self.assertEqual(before.st_mtime_ns,self.sign.stat().st_mtime_ns)
        self.assertEqual(before.st_ino,self.sign.stat().st_ino)
        self.assertEqual((self.source/city.TEAM).read_bytes(),b'unscaled')
    def test_damaged_or_missing_assets_are_repaired(self):
        self.layer()
        self.sign.write_bytes(b'broken')
        self.layer()
        self.assertEqual(self.sign.read_bytes(),b'garden')
        self.team.write_bytes(b'tampered')
        self.layer()
        self.assertEqual(self.team.read_bytes(),b'rescaled')
        self.sign.unlink()
        self.layer()
        self.assertEqual(self.sign.read_bytes(),b'garden')
    def test_failed_team_replacement_preserves_current_layer(self):
        self.layer()
        with patch.object(Path,'replace',side_effect=PermissionError):
            with self.assertRaises(PermissionError):self.layer(30)
        self.assertEqual(self.team.read_bytes(),b'rescaled')
        self.assertEqual(list(self.overlay.parent.iterdir()),[self.overlay])
    def test_wrong_ownership_marker_survives_empty_party(self):
        self.layer()
        marker=self.overlay/'.city-managed'
        marker.write_bytes(b'0')
        with self.assertRaises(RuntimeError):self.layer(None)
        self.assertEqual(marker.read_bytes(),b'0')
    def test_symlink_is_never_used(self):
        self.layer()
        self.sign.unlink()
        try:self.sign.symlink_to(self.source/'sign.bin')
        except OSError:
            # Unprivileged Windows accounts cannot create a symlink. Exercise
            # the reparse-point guard with a simulated directory entry there.
            entry=Mock()
            entry.name='sign.bin'
            entry.stat.return_value.st_file_attributes=league_assets.stat.FILE_ATTRIBUTE_REPARSE_POINT
            with patch.object(league_assets.os,'scandir') as scan:
                scan.return_value.__enter__.return_value=[entry]
                with self.assertRaisesRegex(ValueError,'Unexpected link'):
                    league_assets.inventory(self.source,self.files)
            return
        with self.assertRaises(RuntimeError):self.layer()
        self.assertTrue(self.sign.is_symlink())
    def test_cache_detects_extra_file_even_if_contents_match(self):
        self.assertEqual(league_assets.inventory(self.source,self.files),self.files)
        (self.source/'extra.bin').write_bytes(b'garden')
        with self.assertRaises(ValueError):league_assets.inventory(self.source,self.files)
    def test_new_conflicts_preserve_the_old_team(self):
        self.layer()
        other=self.root/'mods/new/romfs/sign.bin'
        other.parent.mkdir(parents=True)
        other.write_bytes(b'player')
        with self.assertRaises(RuntimeError):self.layer(35)
        self.assertEqual(self.team.read_bytes(),b'rescaled')
        self.assertEqual(other.read_bytes(),b'player')
    def test_unmanaged_files_survive(self):
        self.layer()
        other=self.root/'mods'/city.NAME/'player.txt'
        other.write_bytes(b'player')
        with self.assertRaises(RuntimeError):self.layer()
        self.assertEqual(other.read_bytes(),b'player')
    def test_conflicting_resource(self):
        other=self.root/'mods/old/romfs'/city.TEAM
        other.parent.mkdir(parents=True)
        other.write_bytes(b'other')
        with self.assertRaises(RuntimeError):self.layer()
        self.assertEqual(other.read_bytes(),b'other')
