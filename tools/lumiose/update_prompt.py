"""The Windows update dialog only receives versions from a verified, eligible manifest."""
import hashlib
import os
import subprocess

HELPER_SHA256 = 'e79583233708fc1a36f18549698b2f1048b24851707c9cbe81f93f8f996256ff'
DOWNLOAD = 'https://lumioseonline.site/get/launcher'
BRIDGE_REV = 2


def bundled(root):
    import selfupdate as su
    from managed_bundle import REVIEWED_WINDOWS_MODS
    path = root / 'tools/lumiose/prepackaged.subsdk9'
    digest = su._file_sha(path)
    code = REVIEWED_WINDOWS_MODS.get(digest)
    if not code or code <= 0x01050914 or digest == '65c7ccb076d5d3322b951e7c9f8b608e716bc0170780ab58a337cff1c175eb8a':
        raise RuntimeError('No reviewed Windows mod is available for this package.')
    return su.WindowsRecompOffer(path, code, digest)


def ask(root, revision, code, kind):
    helper = root / 'tools/lumiose/LumioseUpdate.exe'
    if not helper.is_file() or helper.resolve() != helper or hashlib.sha256(helper.read_bytes()).hexdigest() != HELPER_SHA256:
        raise RuntimeError('The update window is missing or changed. Get the complete launcher at ' + DOWNLOAD)
    result = subprocess.run([str(helper), str(revision), str(code), kind], cwd=root)
    if result.returncode not in (0, 1):
        raise RuntimeError('The update window did not finish. Close Lumiose and try again.')
    if result.returncode == 0 and kind == 'full':
        os.startfile(DOWNLOAD)
    return result.returncode == 0 and kind != 'full'
