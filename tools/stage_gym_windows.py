"""Build a local, unsigned Windows candidate from the reviewed, game-free baseline."""
import argparse
import hashlib
import json
from pathlib import Path
import tempfile
from zipfile import ZipFile, ZIP_DEFLATED, ZipInfo

import prepare_windows as gate
import stamp_windows_host as host
import managed_bundle as bundle
import package_release as package
import selfupdate as su

BASE='d1dc45ddd70bd5dc70316b9b5ff7567a50f9c65947213525b6be351012422bb6'
SOURCE=Path(__file__).resolve().parent/'lumiose'
PROGRAMS=('animation_safety auto_launch auto_prepare build_module city_league game_ui_models launcher_app league_assets '
          'object_cache platform_paths raid_scope release_cycle selfupdate setup update_prompt update_compat').split()
INITIAL='tools/lumiose/prepackaged.subsdk9'
LEGACY='2686fde88879b240b10abfab48d66b862d1b61eabbed55e65c8c81a273f212e7'
INTRO="""# Lumiose Online for Windows

## First launch

1. Extract the complete ZA Recomp folder to a writable location.
2. Open **Lumiose Online.exe** and select your own Z-A game files, update 2.0.2 and DLC when asked.
3. Leave the launcher open while it prepares the game. The online mod is included.

## Updating an existing copy

Save and quit the game first. Back up your save before moving or replacing any files.

If your previous launcher offers **Update now**, use it once to install the full Windows release. If you need to install manually, keep your current folder and extract the ZIP separately. Confirm your character loads before removing any old installation. Do not start a new game over an existing save.

After the transition, open **Lumiose Online.exe** and select **Update** when prompted. The launcher checks the mod and launcher together. It may restart once. Wait until any automatic rebuild finishes. **Close for now** keeps your current setup and exits.

If you see **Get full update**, download the full Windows ZIP from https://lumioseonline.site/get/launcher. You do not need the Eden download.

"""


def member(name,data,z):
    path=gate.ROOT+name
    info=ZipInfo(path,(2026,12,28,0,0,0))
    info.compress_type=ZIP_DEFLATED
    z.writestr(info,data,compresslevel=5)


def build(a,out):
    require=gate.require
    gate.asset_url(a.tag)
    require(su._file_sha(a.base)==BASE,'unexpected baseline')
    host.verify_source()
    require(a.tag == host.NEW.decode(), 'Windows host and ZIP must advertise the same version')
    require(su._file_sha(a.host/'lasrecomp.exe') == host.NEW_EXE, 'native host version mismatch')
    require(all(su._file_sha(a.host/f) == host.IMPORT_LIB for f in ('lasrecomp.dll.a','build/lasrecomp.dll.a')),
            'unexpected import library')
    require(su._file_sha(a.reader)==gate.HELPER_SHA and su._file_sha(a.prompt)==gate.ui.HELPER_SHA256,'helper mismatch')
    body=a.module.read_bytes()
    require(package.approved_bundled_mod(INITIAL,body),'review native build ID and hash')
    code=bundle.REVIEWED_WINDOWS_MODS[gate.digest(body)]
    require(code>0x01050914,'private build')
    obj=out/'obj'
    obj.mkdir()
    def blob(data):
        sha=gate.digest(data)
        (obj/sha).write_bytes(data)
        return dict(sha256=sha,size=len(data))
    files={}
    for rel in ('lasrecomp.exe','lasrecomp.dll.a','build/lasrecomp.dll.a'):
        files[rel]=(a.host/rel).read_bytes()
    files['runtime/ui/launcher.mm']=(SOURCE.parents[1]/'runtime/ui/launcher.mm').read_bytes()
    for k in PROGRAMS+['managed_bundle']:
        files[f'tools/lumiose/{k}.py']=(SOURCE/(k+'.py')).read_bytes()
    stamp=out/'stamp.py'
    stamp.write_bytes(files['tools/lumiose/selfupdate.py'])
    package.stamp_revision(stamp,bundle.REVISION,a.seq)
    files['tools/lumiose/selfupdate.py']=stamp.read_bytes()
    stamp.unlink()
    files['tools/lumiose/league.v1.delta']=(SOURCE/'league.v1.delta').read_bytes()
    files[INITIAL]=body
    files['tools/lumiose/league-reader.exe']=a.reader.read_bytes()
    files['tools/lumiose/LumioseUpdate.exe']=a.prompt.read_bytes()
    readme='READ ME - Lumiose Online.md'
    tail=(SOURCE.parents[1]/readme).read_text(encoding='utf-8').split('## Native PC controls',1)[1]
    files[readme]=(INTRO+'## Native PC controls'+tail).encode()
    archive=out/gate.ASSET
    with ZipFile(a.base) as base, ZipFile(archive,'w') as z:
        require(gate.digest(base.read(gate.ROOT+INITIAL))==LEGACY,'wrong legacy build')
        legacy=dict(file='subsdk9',**blob(base.read(gate.ROOT+INITIAL)))
        originals={n.removeprefix(gate.ROOT) for n in base.namelist()}
        for rel in sorted(originals|files.keys()):
            if rel.startswith('tools/lumiose/') and (rel.split('/')[-1].startswith('test_') or rel.endswith('package_release.py')):
                continue
            require(not rel.lower().startswith(('profiles/','extracted/','save/','mods/','cache/','logs/','lumiose/versions/')),rel)
            require(not rel.lower().endswith(('.nsp','.xci','.nca','.nso','.db','.key','.log','.pyc','.sqlite')),rel)
            require(rel.rsplit('/',1)[-1].lower() not in ('main','main.npdm','sdk','rtld','romfs.bin','prod.keys','lasgame.dll','people.json','config.json','update-state.json'),rel)
            data=files[rel] if rel in files else base.read(gate.ROOT+rel)
            if data.startswith(b'NSO0') or rel in package.APPROVED_BUNDLED_MODS:
                require(package.approved_bundled_mod(rel,data),rel)
            if rel.startswith('tools/lumiose/') and rel.endswith('.py'):
                compile(data,rel,'exec')
            member(rel,data,z)
    with ZipFile(archive) as z:
        require(z.testzip() is None,'failed ZIP integrity')
        read=lambda p:z.read(gate.ROOT+p)
        runtime={name:blob(read(name)) for name in su.WINDOWS_RUNTIME}
        runtime['support_sha256']=su.support_fingerprint(read)
        scripts=[]
        for name in PROGRAMS:
            rel='tools/lumiose/'+name+'.py'
            scripts.append(dict(path=rel,**blob(read(rel))))
        m=dict(lumiose_release=2,channel='live',version='1.8.2',version_code=0x01050910,
               min_version=0x01050910,seq=a.seq,server=gate.GAME,mod=legacy,
               notes='Windows Gym League, rooftop raids, menu crash fix and coordinated launcher updates.',
               obj_base=su.DEFAULT_RELEASE_BASE+'obj/',
               windows_recomp=dict(version_code=code,mod=dict(file='subsdk9',**blob(body))),
               launcher=dict(rev=bundle.REVISION,files=scripts,delete=[],version=a.tag),
               windows_runtime=runtime,
               windows_installer=dict(tag=a.tag,sha256=su._file_sha(archive),size=archive.stat().st_size))
        unsigned=(json.dumps(m,sort_keys=True,indent=1)+'\n').encode()
        su.parse_manifest(unsigned)
        gate.check_zip(z,m)
        require(not any('/city-relay/' in n for n in z.namelist()),'private relay in Windows build')
        print(len(z.namelist()),'ZIP entries checked,',len(list(obj.iterdir())),'objects.')
    (out/'release.unsigned.json').write_bytes(unsigned)
    (out/'SHA256SUMS.txt').write_text(m['windows_installer']['sha256']+'  '+archive.name+'\n',encoding='ascii')
    print('Local draft only:',m['windows_installer'])


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    for k in ('base','reader','prompt','module','out','host'):
        ap.add_argument('--'+k,type=Path,required=True)
    ap.add_argument('--tag',required=True)
    ap.add_argument('--seq',type=int,required=True)
    a=ap.parse_args()
    if a.out.exists():
        raise SystemExit('Choose a new folder')
    with tempfile.TemporaryDirectory(dir=a.out.parent) as d:
        temp=Path(d)/'staged'
        temp.mkdir()
        build(a,temp)
        temp.rename(a.out)


if __name__=='__main__':
    main()
