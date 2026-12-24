"""Build a private test game library, reusing verified unchanged local objects."""
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
import os
import subprocess
import sys
import time
from object_cache import ObjectCache, build_key, digest, file_matches, vanilla_index
from platform_paths import WINDOWS, ZIG, old_cpu_build, zig_cpu, zig_runtime

root = Path(__file__).resolve().parents[2]
scratch = Path(os.environ['LUMIOSE_SCRATCH'])
source = root
cache = Path(os.environ['LUMIOSE_GAME_CACHE'])
zigroot = Path(os.environ['LUMIOSE_ZIG_DIR'])
zig = str(zigroot / ZIG)
env = os.environ.copy()
env['ZIG_LIB_DIR'] = str(zigroot / 'lib')
env['ZIG_GLOBAL_CACHE_DIR'] = str(scratch / 'zig-cache')
env['ZIG_LOCAL_CACHE_DIR'] = str(scratch / 'zig-cache')
objdir = Path(os.environ.get('LUMIOSE_OBJECT_DIR', scratch / 'objects'))
objdir.mkdir(exist_ok=True)
generated = Path(os.environ.get('LUMIOSE_GAME_GEN', scratch / 'generated'))
sources = sorted((generated / 'main').glob('*.c')) + sorted((generated / 'sdk').glob('*.c'))
CPU = '-mcpu=' + zig_cpu()  # x86-64-v2 when the runtime built this machine's game code for a CPU without AVX2
RT = zig_runtime(zigroot)
if old_cpu_build():
    print('Building for a CPU without AVX2 / FMA / BMI2: x86-64-v2 game code, v2 runtime libraries', flush=True)

started = time.monotonic()
game_id = Path(os.environ['LUMIOSE_GAME_ID_FILE']).read_text(encoding='utf-8').strip()
if not game_id or any(c not in '0123456789abcdefABCDEF-v' for c in game_id):
    raise RuntimeError('Invalid game-code identification')
flags = ['-O1', '-g0', '-fno-sanitize=all', '-fno-strict-aliasing', '-Wno-return-type',
         '-Wno-unused-label', '-fvisibility=hidden', CPU]
if not WINDOWS:
    flags[:0] = ['-fPIC', '-DGUEST_VOLATILE', '-target', 'x86_64-linux-gnu']
# Test overrides and copied installations must not link v3 code into a v2 build.
vanilla = vanilla_index(cache) if old_cpu_build() == ('-v2-' in game_id) else {}
cache_root = os.environ.get('LUMIOSE_OBJECT_CACHE')
patched = None
if cache_root:
    key = build_key(Path(zig), source / 'runtime', flags, game_id)
    patched = ObjectCache(Path(cache_root) / 'game', key)

def prepare(src):
    source_hash = digest(src)
    existing = vanilla.get(source_hash)
    if existing and file_matches(*existing):
        return existing[0], 'base'
    if patched:
        hit = patched.lookup(source_hash)
        if hit:
            return hit, 'patched'
    out = objdir / (src.stem + '.o')
    args = [zig, 'cc', *flags, '-I', str(source / 'runtime'), '-c', str(src), '-o', str(out)]
    result = subprocess.run(args, env=env, capture_output=True, text=True, errors='replace')
    if result.returncode:
        raise RuntimeError(f'{src.name}: {result.stderr[-4000:]}')
    if digest(src) != source_hash:
        raise RuntimeError(f'{src.name} changed during compilation')
    if patched:
        patched.store(source_hash, out)
    return out, 'compiled'

if not sources:
    raise RuntimeError('No generated game sources')
counts = dict(base=0, patched=0, compiled=0)
by_source = {}
workers = min(12, max(1, (os.cpu_count() or 4) // 2))
with ThreadPoolExecutor(max_workers=workers) as pool:
    pending = {pool.submit(prepare, src): src for src in sorted(sources, key=lambda p: -p.stat().st_size)}
    for future in as_completed(pending):
        obj, kind = future.result()
        by_source[pending[future]] = obj
        counts[kind] += 1
        done = len(by_source)
        if done % 100 == 0 or done == len(sources):
            print(f'Prepared {done}/{len(sources)}; base {counts["base"]}, patched {counts["patched"]}, '
                  f'rebuilt {counts["compiled"]} ({time.monotonic() - started:.1f}s)', flush=True)
# Link in generator order even though large files start first and finish out of order.
objects = [by_source[src] for src in sources]
entry_obj = objdir / 'gamelib_entry.o'
args = [zig, 'cc', '-O1', '-g0', '-fno-sanitize=all', '-fno-strict-aliasing',
        '-fvisibility=hidden', CPU, '-DGAMELIB_ID="' + game_id + '"',
        '-I', str(source / 'runtime'), '-c', str(source / 'tools' / 'gamelib_entry.c'), '-o', str(entry_obj)]
if not WINDOWS: args[2:2] = ['-fPIC', '-DGUEST_VOLATILE', '-target', 'x86_64-linux-gnu']
result = subprocess.run(args, env=env, capture_output=True, text=True, errors='replace')
if result.returncode:
    raise RuntimeError(f'gamelib_entry.c: {result.stderr[-4000:]}')
objects.append(entry_obj)
rsp = scratch / 'patched-objects.rsp'
rsp.write_text(''.join('"' + str(p).replace('\\', '/') + '"\n' for p in objects), encoding='utf-8')
output = os.environ.get('LUMIOSE_GAME_OUTPUT', str(scratch / ('patched-lasgame.dll' if WINDOWS else 'patched-lasgame.so')))
if WINDOWS:
    cmd = [zig, 'lld-link', '@' + str(RT / 'link.rsp'), '-LIBPATH:' + str(RT),
           '-OUT:' + output, '@' + str(rsp), str(source / 'build' / 'lasrecomp.dll.a')]
else:
    cmd = [zig, 'cc', '-target', 'x86_64-linux-gnu', '-shared', '-o', output, '@' + str(rsp)]
result = subprocess.run(cmd, env=env, capture_output=True, text=True, errors='replace')
if result.returncode == 0 and patched:
    patched.prune()
print(f'Link exit {result.returncode}; reused {counts["base"] + counts["patched"]}, '
      f'rebuilt {counts["compiled"]} in {time.monotonic() - started:.1f}s', flush=True)
if result.stderr:
    print(result.stderr[-6000:])
sys.exit(result.returncode)
