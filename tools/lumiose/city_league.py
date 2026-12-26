"""Windows-only Verdant Garden adapter for the published Z-A v0.1.38.6 host."""
from pathlib import Path
import hashlib, mmap, shutil, struct, subprocess, sys, tempfile
from queue import Queue, Empty
from threading import Thread

MOD_SHA='a7b390ca84169f67dae73e997981d31a3a42781c86fe15602708d635eebb75d5'
HELPER_SHA='d617591da5239897f89f50b5a597347a6bf2dcf2e86f4916d91556d7feb064db'
SERVER='127.0.0.1:27778'
VERSION=0x01050913
NAME='!LumioseCityLeague-v1'
TEAM='world/ik_data/trainer/trdata/trdata_array.bin'

def enabled(root):
    return (root/'lumiose/city-test.txt').is_file()

def check_files(root):
    for rel,sha in [('tools/lumiose/prepackaged.subsdk9',MOD_SHA),('tools/lumiose/city-league.exe',HELPER_SHA)]:
        if hashlib.sha256((root/rel).read_bytes()).hexdigest()!=sha:
            raise RuntimeError('City build mismatch. Re-extract the complete test ZIP to a new folder.')

def index_bytes(game):
    from game_ui_models import index_from_image
    if (game/'romfs/arc/data.trpfd').is_file():return (game/'romfs/arc/data.trpfd').read_bytes()
    with (game/'romfs.bin').open('rb') as f,mmap.mmap(f.fileno(),0,access=mmap.ACCESS_READ) as image:
        return bytes(index_from_image(memoryview(image)))

def table(root,game,env):
    idx=index_bytes(game)
    if not 0<len(idx)<=(32<<20):raise RuntimeError('Incorrect gym resource index size')
    result=subprocess.run([str(root/'tools/lumiose/city-league.exe')],cwd=root,env=env,
        input=struct.pack('<I',len(idx))+idx,capture_output=True,timeout=45,
        creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    if result.returncode==10:return None,None
    if result.returncode or not result.stdout or not 1<=result.stdout[0]<=100:
        raise RuntimeError('The native Gym League reader rejected this game index or cache.')
    return result.stdout[0],result.stdout[1:]

def layer(root,game,env):
    from league_assets import prepare
    check_files(root)
    source=prepare(root,game)
    base,data=table(root,game,env)
    mods=root/'mods'
    target=mods/NAME
    if mods.resolve()!=mods or target.resolve()!=target:
        raise RuntimeError('Redirected mods folder. Use a clean City install.')
    mods.mkdir(exist_ok=True)
    if target.exists():
        if not (target/'.city-managed').is_file():raise RuntimeError('City mod directory already in use.')
        # Never remove or replace any unrecognized file in a player's mods folder.
        allowed={f.relative_to(source) for f in source.rglob('*') if f.is_file()}
        if any(x.resolve()!=x or x.is_symlink() or (x.is_file() and x!=target/'.city-managed'
              and (not x.is_relative_to(target/'romfs') or x.relative_to(target/'romfs') not in allowed))
              for x in target.rglob('*')):
            raise RuntimeError('Unexpected files in City overlay. Move this folder aside before launching.')
    if data is None:
        if target.exists():shutil.rmtree(target)
        print('Gym League will activate on the next launch after a party has been saved.',flush=True)
        return None
    if len(data)!=(source/TEAM).stat().st_size:raise RuntimeError('Incorrect gym team table size')
    others=[d for d in mods.iterdir() if d!=target and not d.name.startswith(('.','_')) and (d/'romfs').is_dir()]
    if len(others)>=15:raise RuntimeError('No native layer slot available for the Gym League.')
    for other in others:
        if any((other/'romfs'/f.relative_to(source)).is_file() for f in source.rglob('*') if f.is_file()):
            raise RuntimeError('A mod overrides Gym League resources. Move it out of mods first.')
    with tempfile.TemporaryDirectory(dir=mods,prefix='.league-') as tmp:
        staging=Path(tmp)/'next'
        shutil.copytree(source,staging/'romfs')
        (staging/'.city-managed').write_text('1')
        (staging/'romfs'/TEAM).write_bytes(data)
        prior=Path(tmp)/'previous'
        if target.exists():target.rename(prior)
        try:staging.rename(target)
        except BaseException:
            if prior.exists():prior.rename(target)
            raise
    print(f'Gym League ready. 76 resources verified. Highest party level {base}.',flush=True)
    return base

def start_relay(root):
    """Keep the private test relay alive only while its game process exists."""
    directory=root/'lumiose/city-relay'
    state=root/'lumiose/city-state'
    state.mkdir(exist_ok=True)
    with (state/'relay.log').open('wb') as log:
        child=subprocess.Popen([sys.executable,'-B','-u',str(directory/'city_session.py'),str(state)],
            cwd=directory,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=log,
            creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    results=Queue()
    def read():
        for line in child.stdout:
            if line.strip()==b'CITY READY':
                results.put(True)
                break
        else:results.put(False)
    Thread(target=read,daemon=True).start()
    try:
        if results.get(timeout=40):return child
    except Empty:pass
    child.stdin.close()
    raise RuntimeError('Cannot start the private city session. Close other city tests, check city-network.txt and see lumiose/city-state/relay.log.')
