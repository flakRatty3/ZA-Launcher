"""Check a Windows release from the player side. Only writes local staging files."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import sys
import tempfile
import time
import urllib.request
from urllib.parse import urlsplit
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parent / 'lumiose'))
import selfupdate as su
import update_prompt as ui
from league_assets import DELTA_SHA256
from city_league import HELPER_SHA

FEED = su.DEFAULT_RELEASE_BASE + 'live/'
GAME = '135.148.167.226:27777'
REPO = 'flakRatty3/ZA-Launcher'
ASSET = 'ZA-Recomp-windows.zip'
ROOT = 'ZA Recomp/'
REQUIRED = {'launcher_app', 'auto_launch', 'release_cycle', 'selfupdate', 'update_prompt', 'league_assets',
            'animation_safety', 'platform_paths', 'city_league', 'raid_scope'}
PRIVATE = '65c7ccb076d5d3322b951e7c9f8b608e716bc0170780ab58a337cff1c175eb8a'


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def asset_url(tag):
    require(isinstance(tag, str) and re.fullmatch(r'v[0-9]+(?:\.[0-9]+){2,4}',tag), 'bad Windows release tag')
    return f'https://github.com/{REPO}/releases/download/{tag}/{ASSET}'


def load(url, limit):
    data = su._fetch_bounded(url, limit, 15, time.monotonic()+40)
    require(0 < len(data) <= limit, 'missing or oversized response')
    return data


def github(tag, expected):
    url = asset_url(tag)
    release = json.loads(load('https://api.github.com/repos/'+REPO+'/releases/tags/'+tag, 2<<20))
    require(release['tag_name'] == tag and not release['draft'] and not release['prerelease'], 'not a public stable release')
    matches = [a for a in release['assets'] if a['name']==ASSET and a['state']=='uploaded']
    require(len(matches)==1, 'Windows ZIP is missing or ambiguous')
    item = matches[0]
    require(item['browser_download_url']==url and item.get('digest')=='sha256:'+expected, 'GitHub asset does not match review')
    require(0 < item['size'] <= 1<<30, 'Windows ZIP size invalid')
    return item['size']


def route(tag):
    return ('location = /get/launcher {\n    include snippets/lumiose-headers.conf;\n'
            '    add_header Cache-Control "no-store";\n    return 302 '+asset_url(tag)+';\n}\n')


def verified(raw, signature, previous):
    require(su.WINDOWS and su.verify_signature(raw, signature), 'use Windows and a valid production signature')
    m=su.parse_manifest(raw, channel='live')
    n=m['windows_recomp']
    code=n['version_code']
    rev=m['launcher']['rev']
    require(rev>=ui.BRIDGE_REV and code>0x01050914 and n['mod']['sha256']!=PRIVATE, 'private or obsolete build')
    require(m.get('server') == GAME, 'wrong relay')
    require(re.fullmatch(r'https://lumioseonline\.site/downloads/[a-zA-Z0-9/_-]+/',m['obj_base']), 'unexpected object store')
    installer=m['windows_installer']
    asset_url(installer['tag'])
    require(re.fullmatch('[a-f0-9]{64}',installer['sha256']) and type(installer['size']) is int and
            0 < installer['size'] <= 1<<30, 'bad installer information')
    files={f['path'] for f in m['launcher']['files']}
    require(all('tools/lumiose/'+k+'.py' in files for k in REQUIRED), 'incomplete managed launcher')
    require('windows_runtime' in m, 'the live Windows package must pin both runtime objects')
    payload=[sorted((f['path'], f['sha256']) for f in m['launcher']['files']),
             sorted(m['launcher'].get('delete',[])),m['windows_runtime']]
    pointer=dict(seq=m['seq'],rev=rev,code=code,bridge=ui.BRIDGE_REV,channel='live',digest=digest(raw))
    receipt=dict(pointer=pointer, launcher=digest(json.dumps(payload,sort_keys=True).encode()),
                 mod=n['mod']['sha256'], installer=installer)
    if previous is not None:
        old=previous['pointer']
        if previous!=receipt:
            require(pointer['seq']>old['seq'] and rev>=old['rev'] and code>=old['code'], 'reused sequence or downgrade')
            require(rev>old['rev'] or code>old['code'], 'no version advance')
            require(rev>old['rev'] or previous['launcher']==receipt['launcher'], 'changed launcher needs a new revision')
            require(code>old['code'] or previous['mod']==receipt['mod'], 'changed mod needs a new version')
            require(installer['tag']!=previous['installer']['tag'], 'do not replace a published tag')
    return m,receipt


def check_zip(z, m):
    names=z.namelist()
    require(len(names)==len({s.casefold() for s in names}), 'duplicate files in ZIP')
    for s in names:
        low=s.lower()
        require(s.startswith(ROOT) and '..' not in s.split('/') and '\\' not in s and ':' not in s and
                not any(x in low for x in ('/city-test.txt','/city-league.exe','/paldea','/galar','/extracted/','/save/',
                                             '/channel.txt','/prod.keys','.nsp','.xci','/romfs.bin')), 'unexpected package entry')
    def read(name, limit=128<<20):
        info=z.getinfo(ROOT+name)
        require(info.file_size<=limit, 'oversized ZIP entry')
        return z.read(info)
    def same(name, item):
        data=read(name,item['size'])
        require(len(data)==item['size'] and digest(data)==item['sha256'], 'ZIP mismatch for '+name)
    require(read('Lumiose Online.exe',16<<20).startswith(b'MZ'), 'missing launcher')
    require(digest(read('tools/lumiose/LumioseUpdate.exe',2<<20))==ui.HELPER_SHA256,'wrong Update button')
    require(digest(read('tools/lumiose/league.v1.delta'))==DELTA_SHA256,'wrong Gym League data')
    require(digest(read('tools/lumiose/league-reader.exe',16<<20))==HELPER_SHA,'wrong party reader')
    same('tools/lumiose/prepackaged.subsdk9',m['windows_recomp']['mod'])
    for item in m['launcher']['files']:
        same(item['path'],item)
    for name in m['launcher'].get('delete',[]):
        require(ROOT+name not in names,'obsolete file still packaged')
    runtime=m['windows_runtime']
    for name in su.WINDOWS_RUNTIME:
        same(name,runtime[name])
    same('lasrecomp.dll.a',runtime['build/lasrecomp.dll.a'])
    entry=read('tools/lumiose/launcher_app.py')
    marker=re.findall(rb"(?m)^LAUNCHER_VERSION = '([^']+)'",entry)
    require(len(marker)==1 and re.fullmatch(rb'v\d+(?:\.\d+){2,4}',marker[0]),'missing native entry version')
    require(marker[0]+b'\0' in read('lasrecomp.exe') and marker[0] != b'v0.1.38.6',
            'native launcher restart would return to the old host')
    require(su.support_fingerprint(read)==runtime['support_sha256'], 'incompatible support files')
    code=read('tools/lumiose/selfupdate.py')
    require(re.search(rb'(?m)^MIN_SEQ = '+str(m['seq']).encode()+rb'\s*$',code),
            'launcher release sequence floor does not match this package')
    require(re.search(rb'(?m)^BUILD_LAUNCHER_REV = '+str(m['launcher']['rev']).encode()+rb'\s*$',code),
            'launcher build revision differs from signed release')


class RouteCheck(urllib.request.HTTPRedirectHandler):
    def __init__(self, url):
        self.url=url
        self.first=True

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if self.first:
            require(newurl==self.url and code in (302,307),'website does not point at the reviewed ZIP')
            self.first=False
        else:
            u=urlsplit(newurl)
            require(u.scheme=='https' and u.hostname in ('github.com','release-assets.githubusercontent.com',
                    'objects.githubusercontent.com'),'unexpected GitHub redirect')
        return super().redirect_request(req,fp,code,msg,headers,newurl)


def check_download(m):
    installer=m['windows_installer']
    tag=installer['tag']
    require(github(tag,installer['sha256'])==installer['size'], 'wrong GitHub asset size')
    guard=RouteCheck(asset_url(tag))
    opener=urllib.request.build_opener(guard)
    sha=hashlib.sha256()
    with tempfile.TemporaryFile() as f:
        with opener.open(ui.DOWNLOAD,timeout=45) as r:
            require(not guard.first and r.status==200,'website must redirect to GitHub')
            while chunk:=r.read(1<<20):
                require(f.tell()+len(chunk)<=installer['size'],'ZIP too large')
                f.write(chunk)
                sha.update(chunk)
        require(f.tell()==installer['size'] and sha.hexdigest()==installer['sha256'],'wrong ZIP downloaded')
        with zipfile.ZipFile(f) as z:
            check_zip(z,m)


def check_objects(m):
    items=[m['windows_recomp']['mod'], *m['launcher']['files']]
    items.extend(m['windows_runtime'][name] for name in su.WINDOWS_RUNTIME)
    with tempfile.TemporaryDirectory() as d:
        for item in items:
            sha=item['sha256']
            dest=Path(d)/sha
            if dest.exists():
                require(dest.stat().st_size==item['size'],'conflicting download sizes')
            else:
                su._download(m['obj_base'],sha,item['size'],dest,35)


def prepare(out,previous):
    require(not out.exists(),'use a new, empty staging path for each run')
    raw=load(FEED+su.MANIFEST_NAME,su.MANIFEST_MAX)
    sig=load(FEED+su.SIGNATURE_NAME,su.SIG_LEN)
    m,receipt=verified(raw,sig,previous)
    check_download(m)
    check_objects(m)
    require(load(FEED+su.MANIFEST_NAME,su.MANIFEST_MAX)==raw and load(FEED+su.SIGNATURE_NAME,su.SIG_LEN)==sig,
            'website changed during validation')
    out.parent.mkdir(exist_ok=True,parents=True)
    # Atomic promotion of a complete local candidate. No live relay access.
    with tempfile.TemporaryDirectory(dir=out.parent) as tmp:
        stage=Path(tmp)/'candidate'
        (stage/'managed').mkdir(parents=True)
        su._write_json(stage/'receipt.json',receipt)
        su._write_json(stage/'managed/windows.json',receipt['pointer'])
        su._write_json(stage/'managed/windows.floor',receipt['pointer'])
        stage.rename(out)
    return receipt['pointer']


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    kind=ap.add_mutually_exclusive_group(required=True)
    kind.add_argument('--route',nargs=2,metavar=('TAG','REVIEWED_SHA256'))
    kind.add_argument('--verify-live',action='store_true')
    prev=ap.add_mutually_exclusive_group()
    prev.add_argument('--bootstrap',action='store_true')
    prev.add_argument('--previous',type=Path)
    ap.add_argument('--out',required=True,type=Path)
    a=ap.parse_args()
    if a.route:
        tag,sha=a.route
        require(re.fullmatch('[0-9a-f]{64}',sha),'expected the reviewed ZIP SHA-256')
        size=github(tag,sha)
        with a.out.open('x',encoding='utf-8',newline='\n') as f:
            f.write(route(tag))
        print('Verified route metadata for',size,'bytes. Preview only.')
    else:
        require(a.bootstrap or a.previous,'provide the previous receipt or explicitly choose first publication')
        prior=json.loads(a.previous.read_bytes()) if a.previous else None
        print('Verified. Local only.',prepare(a.out,prior))


if __name__=='__main__':
    try:
        main()
    except Exception as exc:
        raise SystemExit('BLOCKED. No announcement. '+str(exc))
