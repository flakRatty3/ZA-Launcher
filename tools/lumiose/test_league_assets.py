import json
from pathlib import Path
import struct
import unittest
import zlib
from build_league_delta import diff
import league_assets as assets

class LeagueAssets(unittest.TestCase):
    def test_round_trip(self):
        base=bytes(range(256))*10
        for target in [b'',base,b'added'+base[89:1112]+b'end',base[15:]+base[:15]]:
            self.assertEqual(assets.apply(base,diff(base,target),len(target)),target)

    def test_invalid_reference(self):
        with self.assertRaises(ValueError):
            assets.apply(b'a',struct.pack('<III',0,1,2),2)

    def test_package_and_native_manifest_agree(self):
        path=Path(__file__).with_name('league.v1.delta')
        raw=path.read_bytes()
        self.assertEqual(assets.digest(raw),assets.DELTA_SHA256)
        header,body=zlib.decompress(raw).split(b'\n',1)
        entries=json.loads(header)
        self.assertEqual(len(entries),76)
        native=(path.parents[2]/'runtime/league_manifest.inc').read_text()
        offset=0
        for name,(_,digest,start,length,size) in entries.items():
            self.assertEqual(start,offset)
            offset+=length
            self.assertIn('{"%s","%s",%d}'%(name,digest,size),native)
        self.assertEqual(offset,len(body))
