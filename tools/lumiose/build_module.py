"""Compile the local experiment; generated files and outputs stay in this workspace."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import os
import subprocess
import sys
from platform_paths import WINDOWS, ZIG, old_cpu_build, zig_runtime
from object_cache import ObjectCache, build_key, digest, compiler_workers, windows_available_mb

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
bootstrap = None
cache_root = os.environ.get('LUMIOSE_OBJECT_CACHE')
if cache_root and WINDOWS:
    # Zig defaults to the host CPU for the normal Windows module build.
    identity = [Path(os.environ['LUMIOSE_GAME_ID_FILE']).read_text().strip(),
                os.environ.get('PROCESSOR_IDENTIFIER', ''), os.environ.get('PROCESSOR_ARCHITECTURE', '')]
    key = build_key(Path(zig), source / 'runtime', flags, identity)
    cache = ObjectCache(Path(cache_root) / ('bootstrap' if generated.name == 'bootstrap' else 'module'), key)
    if generated.name == 'lumiose':
        bootstrap = ObjectCache(Path(cache_root) / 'bootstrap', key)

def compile_one(src):
    reusable = cache and src.parent == generated
    if reusable:
        source_hash = digest(src)
        hit, kind = cache.lookup_with_bootstrap(source_hash, bootstrap)
        if hit:
            return hit, kind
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
    return out, 'compiled'

workers = compiler_workers(os.cpu_count(), windows_available_mb()) if WINDOWS else 6
with ThreadPoolExecutor(max_workers=workers) as pool:
    pending = {src: pool.submit(compile_one, src) for src in sorted(files, key=lambda p: -p.stat().st_size)}
    results = [pending[src].result() for src in files]
objects = [obj for obj, _ in results]
hits = sum(kind != 'compiled' for _, kind in results)
shared = sum(kind == 'bootstrap' for _, kind in results)
print(f'Compiled {len(objects) - hits} objects, reused {hits} ({shared} from bootstrap, {workers} workers)', flush=True)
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
