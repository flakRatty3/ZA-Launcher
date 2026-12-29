"""Release rehearsal. Uses only synthetic assets and the existing local test signer."""
from pathlib import Path
import functools
import io
import json
import tempfile
import unittest
from unittest.mock import patch
import zipfile
import prepare_windows as g
import test_selfupdate as fx


class WindowsGate(unittest.TestCase):
    def setUp(self):
        td=tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.work=Path(td.name)
        self.out=self.work/'candidate'
        self.site=fx.Site(self.work/'site')
        self.addCleanup(self.site.close)
        self.items={name:name.encode() for name in g.su.RUNTIME_SUPPORT}
        scripts={'tools/lumiose/'+k+'.py':b'MIN_SEQ = 80\nBUILD_LAUNCHER_REV = 2\n' for k in g.REQUIRED}
        scripts['tools/lumiose/launcher_app.py'] = b"LAUNCHER_VERSION = 'v0.1.38.7'\n"
        self.items.update(scripts)
        self.m=fx.release(self.site,seq=80,launcher_files=scripts)
        def obj(data):
            return dict(sha256=self.site.obj(data),size=len(data))
        runtime=dict(support_sha256=g.su.support_fingerprint(self.items.__getitem__))
        for name in g.su.WINDOWS_RUNTIME:
            self.items[name]=b'MZ v0.1.38.7\0' if name=='lasrecomp.exe' else name.encode()
            runtime[name]=obj(self.items[name])
        self.items['lasrecomp.dll.a']=self.items['build/lasrecomp.dll.a']
        self.items['Lumiose Online.exe']=b'MZ fixture'
        self.items['tools/lumiose/LumioseUpdate.exe']=b'button'
        self.items['tools/lumiose/league.v1.delta']=b'league'
        self.items['tools/lumiose/league-reader.exe']=b'reader'
        self.items['tools/lumiose/prepackaged.subsdk9']=b'native mod'
        self.m.update(lumiose_release=2,server=g.GAME,windows_runtime=runtime,
            obj_base='https://lumioseonline.site/downloads/release/obj/',
            windows_recomp=dict(version_code=0x01050915,mod=dict(file='subsdk9',**obj(b'native mod'))),
            windows_installer=dict(tag='v1.2.3',sha256='f'*64,size=300000000))
        self.enterContext(patch.object(g.su,'WINDOWS',True))
        self.enterContext(patch.object(g.su,'verify_signature',functools.partial(g.su.verify_signature,n_hex=fx.TEST_N_HEX)))
        self.enterContext(patch.object(g.ui,'HELPER_SHA256',g.digest(b'button')))
        self.enterContext(patch.object(g,'DELTA_SHA256',g.digest(b'league')))
        self.enterContext(patch.object(g,'HELPER_SHA',g.digest(b'reader')))
        self.enterContext(patch.object(g,'FEED',self.site.base+'live/'))
        self.enterContext(patch.object(g,'check_download',side_effect=self.local_zip))
        download=g.su._download
        self.enterContext(patch.object(g.su,'_download',side_effect=lambda base,*a:download(self.site.base+'obj/',*a)))

    def local_zip(self,m):
        buf=io.BytesIO()
        with zipfile.ZipFile(buf,'w') as z:
            for name,data in self.items.items():
                z.writestr(g.ROOT+name,data)
        with zipfile.ZipFile(buf) as z:
            g.check_zip(z,m)

    def test_single_verified_pointer_and_floor(self):
        raw=self.site.publish(self.m)
        notice=g.prepare(self.out,None)
        self.assertEqual(notice,dict(seq=80,code=0x01050915,rev=2,bridge=2,digest=g.digest(raw),channel='live'))
        for ext in ('json','floor'):
            self.assertEqual(json.loads((self.out/('managed/windows.'+ext)).read_bytes()),notice)
        with self.assertRaises(ValueError):
            g.prepare(self.out,None)

    def test_reject_partial_or_wrong_windows_asset(self):
        self.site.publish(self.m)
        self.items['tools/lumiose/prepackaged.subsdk9']=b'wrong'
        with self.assertRaisesRegex(ValueError,'ZIP mismatch'):
            g.prepare(self.out,None)
        self.assertFalse(self.out.exists())

    def test_unavailable_object_does_not_announce(self):
        self.site.publish(self.m)
        (self.site.dir/'obj'/g.digest(b'native mod')).write_bytes(b'mismatched')
        with self.assertRaises((g.su.UpdateError,OSError)):
            g.prepare(self.out,None)
        self.assertFalse(self.out.exists())

    def test_new_zip_cannot_keep_old_native_host(self):
        data=b'MZ v0.1.38.6\0'
        self.items['lasrecomp.exe']=data
        self.m['windows_runtime']['lasrecomp.exe']=dict(size=len(data),sha256=self.site.obj(data))
        self.site.publish(self.m)
        with self.assertRaisesRegex(ValueError,'old host'):
            g.prepare(self.out,None)
        self.assertFalse(self.out.exists())

    def test_no_test_build_no_private_server_no_bad_signature(self):
        for key,val in [('server','127.0.0.1:27778'),('channel','test')]:
            self.site.publish(dict(self.m,**{key:val}))
            with self.assertRaises((ValueError,g.su.UpdateError)):
                g.prepare(self.out,None)
        self.site.publish(self.m,tamper_sig=True)
        with self.assertRaisesRegex(ValueError,'signature'):
            g.prepare(self.out,None)
        self.m['windows_recomp']['mod']['sha256']=g.PRIVATE
        self.site.publish(self.m)
        with self.assertRaisesRegex(ValueError,'private'):
            g.prepare(self.out,None)
        self.assertFalse(self.out.exists())

    def test_monotonic_release_and_immutable_versions(self):
        def sign(previous):
            raw=self.site.publish(self.m)
            return g.verified(raw,(self.site.dir/'live/release.json.sig').read_bytes(),previous)[1]
        first=sign(None)
        self.m['windows_installer']['tag']='v1.2.4'
        self.m['launcher']['rev']+=1
        with self.assertRaisesRegex(ValueError,'sequence'):
            sign(first)
        self.m['seq']+=1
        sign(first)
        self.m['windows_recomp']['mod']['sha256']='c'*64
        with self.assertRaisesRegex(ValueError,'changed mod'):
            sign(first)
        self.m['windows_recomp']['version_code']+=1
        self.m['launcher']['rev']-=1
        sign(first)
        self.m['launcher']['files'][0]['sha256']='c'*64
        with self.assertRaisesRegex(ValueError,'changed launcher'):
            sign(first)

    def test_route_pinning(self):
        self.assertIn(g.asset_url('v1.2.3'),g.route('v1.2.3'))
        with self.assertRaises(ValueError):
            g.route('../other')
        with self.assertRaises(ValueError):
            g.RouteCheck(g.asset_url('v1.2.3')).redirect_request(None,None,302,'',{},g.asset_url('v1.2.2'))
