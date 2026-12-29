"""Integration tests with a disposable signed local feed, without player data or production keys."""
import unittest
from unittest.mock import Mock, patch
import boot
import selfupdate as su
import release_cycle as rc
import test_release_cycle as fixtures
from test_selfupdate import Recording


@patch.object(su,'WINDOWS',True)
class WindowsDecision(unittest.TestCase):
    def setUp(self):
        self.fx=fixtures.ReleaseCycleTests()
        self.fx.setUp()
        self.addCleanup(self.fx.doCleanups)
        self.confirm=Mock(return_value=True)

    def offer(self,ready=False,rev=2,runtime=False):
        f=self.fx
        code=fixtures.CODE
        native=b'matched standalone test module'
        digest=f.site.obj(native)
        f.m['windows_recomp']=dict(version_code=code,mod=dict(file='subsdk9',size=len(native),sha256=digest))
        f.m['launcher']['rev']=rev
        if rev==1:f.m['launcher']['files']=[]
        if ready:
            su._write_json(f.active,dict(version=list(code.to_bytes(4,'big')),windows_recomp=True,
                prepared_download_sha256=digest,active_hashes={'subsdk9':digest}))
        if runtime:f.runtime_release()
        else:f.site.publish(f.m)
        Recording.requests.clear()
        return f.update(approval=self.confirm,managed=True)

    def test_launcher_only(self):
        r=self.offer(ready=True)
        self.assertTrue(r.restart)
        self.assertIsNone(r.windows_recomp)
        self.assertEqual(self.confirm.call_args.args[-1],'launcher')
        self.assertFalse((self.fx.root/rc.NATIVE).exists())

    def test_mod_only(self):
        r=self.offer(rev=1)
        self.assertFalse(r.restart)
        self.assertIsNotNone(r.windows_recomp)
        self.assertEqual(self.confirm.call_args.args[-1],'mod')
        self.assertFalse(self.fx.mod.exists())

    def test_both_pinned_one_decision_no_extra_download_or_next_prompt(self):
        r=self.offer(runtime=True)
        f=self.fx
        self.assertTrue(r.restart)
        self.assertEqual(self.confirm.call_args.args[-1],'both')
        self.assertEqual(len(Recording.requests),len(set(Recording.requests)))
        with patch.object(su,'_open',side_effect=AssertionError('restart attempted network')):
            resumed=f.update(may_restart=False,approval=self.confirm)
        self.assertFalse(resumed.restart)
        active={'version':list(r.cycle.code.to_bytes(4,'big')),'windows_recomp':True,
                'prepared_download_sha256':r.cycle.sha256,'active_hashes':{'subsdk9':r.cycle.sha256}}
        su._write_json(f.active,active)
        resumed.cycle.commit(f.root,active)
        boot.mark_healthy(f.root)
        warm=f.update(approval=self.confirm)
        self.assertFalse(warm.cycle.changed)
        self.assertEqual(self.confirm.call_count,1)

    def test_decline_no_object_download_or_activation(self):
        self.confirm.return_value=False
        r=self.offer()
        self.assertTrue(r.cancelled)
        self.assertFalse(r.restart)
        self.assertIsNone(r.cycle)
        self.assertFalse(boot.has_pending(self.fx.root))
        self.assertFalse(any('/obj/' in p for p in Recording.requests))
        self.assertEqual(self.fx.helper.read_bytes(),b'# old helper\n')

    def test_unavailable_dialog_fails_before_download(self):
        self.confirm.side_effect=RuntimeError('unavailable')
        r=self.offer()
        self.assertTrue(r.cancelled)
        self.assertIn('unavailable',r.fault)
        self.assertFalse(boot.has_pending(self.fx.root))

    def test_queued_old_card_is_preserved_outside_the_native_transaction(self):
        su._write_bytes(self.fx.mod,b'waiting')
        r=self.offer()
        self.assertTrue(r.restart)
        self.assertEqual(self.confirm.call_count,1)
        self.assertEqual(self.fx.mod.read_bytes(),b'waiting')
        self.assertEqual((self.fx.root/rc.NATIVE).read_bytes(),b'matched standalone test module')

    def test_managed_rejects_eden_only_feed(self):
        r=self.fx.update(approval=self.confirm,managed=True)
        self.assertTrue(r.errors)
        self.confirm.assert_not_called()
        self.assertFalse(boot.has_pending(self.fx.root))

    def test_full_zip_transition_reuses_local_mod_without_second_prompt(self):
        f=self.fx
        su._write_bytes(f.root/'tools/lumiose/prepackaged.subsdk9',b'matched standalone test module')
        su._write_bytes(f.helper,b'new = True\n')
        su._write_bytes(f.mod,b'preserve the old card')
        with patch.object(su,'BUILD_LAUNCHER_REV',2):
            r=self.offer()
        self.confirm.assert_not_called()
        self.assertFalse(r.restart)
        self.assertIsNotNone(r.windows_recomp)
        self.assertFalse(any('/obj/' in p for p in Recording.requests))
        self.assertEqual(f.mod.read_bytes(),b'preserve the old card')

    def test_full_package_fallback(self):
        with patch.object(su,'support_fingerprint',side_effect=['a'*64,'b'*64]):
            r=self.offer(runtime=True)
        self.assertEqual(self.confirm.call_args.args[-1],'full')
        self.assertTrue(r.cancelled)
        self.assertFalse(boot.has_pending(self.fx.root))
