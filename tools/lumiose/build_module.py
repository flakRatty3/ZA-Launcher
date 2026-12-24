"""Compile the local experiment; generated files and outputs stay in this workspace."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import os
import subprocess
import sys
from platform_paths import WINDOWS, ZIG, old_cpu_build, zig_runtime
from object_cache import ObjectCache, build_key, digest

root = Path(__file__).resolve().parents[2]
probe = root / 'tools' / 'lumiose'
source = root
zigroot = Path(os.environ['LUMIOSE_ZIG_DIR'])
zig = str(zigroot / ZIG)
env = os.environ.copy()
env['ZIG_LIB_DIR'] = str(zigroot / 'lib')
cache_dir = Path(os.environ['LUMIOSE_SCRATCH']) / 'zig-cache'
env['ZIG_GLOBAL_CACHE_DIR'] = str(cache_dir)
env['ZIG_LOCAL_CACHE_DIR'] = str(cache_dir)
objdir = Path(os.environ.get('LUMIOSE_MODULE_OBJECT_DIR', probe / 'objects'))
objdir.mkdir(exist_ok=True)
generated = Path(os.environ.get('LUMIOSE_GENERATED_DIR', probe / 'generated-branch'))
files = sorted(generated.glob('*.c'))
files.append(source / 'tools' / 'lumiose_test_entry.c')
flags = ['-O0', '-g0', '-fno-sanitize=all', '-fno-strict-aliasing', '-Wno-return-type',
         '-Wno-unused-label', *(['-mcpu=x86_64_v2'] if old_cpu_build() else []), '-DLUMIOSE_TEST_CODE']
if not WINDOWS:
    flags[:0] = ['-fPIC', '-DGUEST_VOLATILE', '-target', 'x86_64-linux-gnu']
cache = None
cache_root = os.environ.get('LUMIOSE_OBJECT_CACHE')
if cache_root and WINDOWS:
    # Zig defaults to the host CPU for the normal Windows module build.
    identity = [Path(os.environ['LUMIOSE_GAME_ID_FILE']).read_text().strip(),
                os.environ.get('PROCESSOR_IDENTIFIER', ''), os.environ.get('PROCESSOR_ARCHITECTURE', '')]
    key = build_key(Path(zig), source / 'runtime', flags, identity)
    cache = ObjectCache(Path(cache_root) / ('bootstrap' if generated.name == 'bootstrap' else 'module'), key)

def compile_one(src):
    reusable = cache and src.parent == generated
    if reusable:
        source_hash = digest(src)
        hit = cache.lookup(source_hash)
        if hit:
            return hit, True
    out = objdir / (src.stem + '.o')
    args = [zig, 'cc', *flags,
            '-I', str(source / 'runtime'), '-c', str(src), '-o', str(out)]
    result = subprocess.run(args, env=env, capture_output=True, text=True, errors='replace')
    if result.returncode:
        raise RuntimeError(f'{src.name}: {result.stderr}')
    if reusable:
        if digest(src) != source_hash:
            raise RuntimeError(f'{src.name} changed during compilation')
        cache.store(source_hash, out)
    return out, False

with ThreadPoolExecutor(max_workers=6) as pool:
    results = list(pool.map(compile_one, files))
objects = [obj for obj, _ in results]
hits = sum(reused for _, reused in results)
print(f'Compiled {len(objects) - hits} objects, reused {hits}', flush=True)
output = Path(os.environ.get('LUMIOSE_LIBRARY_OUTPUT', probe / 'lumiose-test.dll'))
if WINDOWS:
    cmd = [zig, 'lld-link', '@' + str(zig_runtime(zigroot) / 'link.rsp'),
           '-LIBPATH:' + str(zig_runtime(zigroot)), '-OUT:' + str(output),
           *map(str, objects), str(source / 'build' / 'lasrecomp.dll.a')]
else:
    cmd = [zig, 'cc', '-target', 'x86_64-linux-gnu', '-shared', '-o', str(output), *map(str, objects)]
result = subprocess.run(cmd, env=env, capture_output=True, text=True, errors='replace')
print(result.stderr)
if result.returncode == 0 and cache:
    cache.prune()
sys.exit(result.returncode)
