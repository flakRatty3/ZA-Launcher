"""Windows-only Verdant Garden adapter for the published Z-A v0.1.38.6 host."""
from pathlib import Path
import hashlib, mmap, shutil, struct, subprocess, sys, tempfile
from queue import Queue, Empty
from threading import Thread
from concurrent.futures import ThreadPoolExecutor

MOD_SHA='65c7ccb076d5d3322b951e7c9f8b608e716bc0170780ab58a337cff1c175eb8a'
HELPER_SHA='d617591da5239897f89f50b5a597347a6bf2dcf2e86f4916d91556d7feb064db'
SERVER='127.0.0.1:27778'
VERSION=0x01050914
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
    reader='city-league.exe' if enabled(root) else 'league-reader.exe'
    result=subprocess.run([str(root/'tools/lumiose'/reader)],cwd=root,env=env,
        input=struct.pack('<I',len(idx))+idx,capture_output=True,timeout=45,
        creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    if result.returncode==10:return None,None
    if result.returncode or not result.stdout or not 1<=result.stdout[0]<=100:
        raise RuntimeError('The native Gym League reader rejected this game index or cache.')
    return result.stdout[0],result.stdout[1:]

def layer(root,game,env,*,managed=False):
    from league_assets import digest, inventory, prepare_with_manifest
    if managed:
        reader=root/'tools/lumiose/league-reader.exe'
        if enabled(root) or reader.resolve()!=reader or digest(reader.read_bytes())!=HELPER_SHA:
            raise RuntimeError('The Gym League reader needs the full Windows update.')
    else:
        check_files(root)
    source,assets=prepare_with_manifest(root,game)
    mods=root/'mods'
    target=mods/NAME
    if mods.resolve()!=mods or target.resolve()!=target:
        raise RuntimeError('Redirected mods folder. Use a clean City install.')
    mods.mkdir(exist_ok=True)
    expected={'romfs/'+key:value for key,value in assets.items()}
    expected['.city-managed']=(1,digest(b'1'))
    exists=target.exists()
    if exists:
        # The native reader always samples the current party. Independently check
        # the mounted copy against the pinned manifest, even on a warm launch.
        with ThreadPoolExecutor(max_workers=1) as pool:
            pending=pool.submit(table,root,game,env)
            try:
                current=inventory(target,expected)
            except ValueError as exc:
                raise RuntimeError('Unexpected files in City overlay. Move this folder aside before launching.') from exc
            if current.get('.city-managed')!=expected['.city-managed']:
                raise RuntimeError('City mod directory already in use.')
            base,data=pending.result()
    else:
        base,data=table(root,game,env)
    if data is None:
        if exists:shutil.rmtree(target)
        print('Gym League will activate on the next launch after a party has been saved.',flush=True)
        return None
    if len(data)!=assets[TEAM][0]:raise RuntimeError('Incorrect gym team table size')
    others=[d for d in mods.iterdir() if d!=target and not d.name.startswith(('.','_')) and (d/'romfs').is_dir()]
    if len(others)>=15:raise RuntimeError('No native layer slot available for the Gym League.')
    for other in others:
        if any((other/'romfs'/name).is_file() for name in assets):
            raise RuntimeError('A mod overrides Gym League resources. Move it out of mods first.')
    team='romfs/'+TEAM
    expected[team]=(len(data),digest(data))
    changed={name for name in expected if not exists or current.get(name)!=expected[name]}
    if changed:
        with tempfile.TemporaryDirectory(dir=mods,prefix='.league-') as tmp:
            staged=Path(tmp)/'next'
            if changed=={team} and (target/team).parent.is_dir():
                # A new strongest party member only changes the trainer table.
                staged.write_bytes(data)
                staged.replace(target/team)
            else:
                # Install or repair a complete set without modifying the source.
                for name,(size,sha) in assets.items():
                    path=staged/'romfs'/name
                    path.parent.mkdir(parents=True,exist_ok=True)
                    if name==TEAM:
                        path.write_bytes(data)
                    else:
                        content=(source/name).read_bytes()
                        if len(content)!=size or digest(content)!=sha:
                            raise RuntimeError('Gym resource changed during installation.')
                        path.write_bytes(content)
                (staged/'.city-managed').write_bytes(b'1')
                prior=Path(tmp)/'previous'
                if exists:target.rename(prior)
                try:staged.rename(target)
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
