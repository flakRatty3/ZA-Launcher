"""A hidden renderer retry must not outlive startup verification."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
import auto_prepare


@unittest.skipUnless(os.name == 'nt', 'Windows job lifetime')
class WindowsProbe(unittest.TestCase):
    def retry_child(self, fail):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            marker = folder / 'ready'
            child = ("from pathlib import Path\nimport time\n"
                     "with Path('owned').open('wb') as stream:\n"
                     "    Path('ready').touch()\n"
                     "    time.sleep(15)\n")
            command = [sys.executable, '-I', '-S', '-c',
                       "import subprocess, sys; subprocess.Popen([sys.executable, '-I', '-S', '-c', sys.argv[1]])", child]
            try:
                with auto_prepare._probe_process(command, cwd=tmp, stdout=subprocess.DEVNULL,
                        stderr=subprocess.STDOUT, creationflags=subprocess.CREATE_NO_WINDOW) as (parent, alive):
                    self.assertEqual(parent.wait(timeout=6), 0)
                    until = time.monotonic() + 6
                    while not marker.exists() and time.monotonic() < until:
                        time.sleep(.025)
                    self.assertTrue(marker.is_file())
                    self.assertTrue(alive())
                    if fail:
                        raise TimeoutError('injected')
            except TimeoutError:
                if not fail:
                    raise
            self.assertIsNotNone(parent.returncode)
            # Windows refuses the rename while the simulated renderer owns the handle.
            end = time.monotonic() + 2
            while True:
                try:
                    (folder / 'owned').rename(folder / 'released')
                    break
                except PermissionError:
                    if time.monotonic() > end:
                        raise
                    time.sleep(.025)

    def test_retry_reaped_on_success(self):
        self.retry_child(False)

    def test_retry_reaped_on_timeout(self):
        self.retry_child(True)
