import hashlib,json,os,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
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
        self.state.write_text(json.dumps(dict(version=[1,5,9,18])))
        self.source=self.root/'cache'
        f=self.source/city.TEAM
        f.parent.mkdir(parents=True)
        f.write_bytes(b'unscaled')
    def test_bundle_exclusively_for_private_channel(self):
        with patch.object(city,'MOD_SHA',hashlib.sha256(b'staging').hexdigest()):
            self.assertIsNone(release_cycle.packaged_upgrade(self.root))
            (self.folder/'city-test.txt').touch()
            self.assertIsNone(release_cycle.packaged_upgrade(self.root))
            (self.folder/'channel.txt').write_text('test\n')
            self.assertEqual(release_cycle.packaged_upgrade(self.root).version_code,0x01050913)
            self.state.write_text(json.dumps(dict(version=[1,5,9,19])))
            self.assertIsNone(release_cycle.packaged_upgrade(self.root))
            self.state.write_text(json.dumps(dict(version=[1,5,9,18],windows_recomp=True)))
            self.assertEqual(release_cycle.packaged_upgrade(self.root).version_code,city.VERSION)
            self.bundle.write_bytes(b'different')
            self.assertIsNone(release_cycle.packaged_upgrade(self.root))
    def test_bundle_hash_required(self):
        with self.assertRaises(RuntimeError):city.check_files(self.root)
    def layer(self,level=20):
        with patch.object(city,'check_files'),patch.object(league_assets,'prepare',return_value=self.source),\
             patch.object(city,'table',return_value=(level,b'rescaled' if level else None)):
            return city.layer(self.root,self.root,os.environ)
    def test_rebuild_and_missing_party_clear_stale_layer(self):
        self.assertEqual(self.layer(),20)
        f=self.root/'mods'/city.NAME/'romfs'/city.TEAM
        self.assertEqual(f.read_bytes(),b'rescaled')
        self.assertEqual((self.source/city.TEAM).read_bytes(),b'unscaled')
        self.assertEqual(self.layer(30),30)
        self.assertIsNone(self.layer(None))
        self.assertFalse(f.exists())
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
