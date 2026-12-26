from pathlib import Path
import random
import struct
import tempfile
import unittest

from fast_retarget import changed_words
from object_cache import ObjectCache, build_key, digest, file_matches, restore_sources, save_sources, vanilla_index, compiler_workers


class CacheTests(unittest.TestCase):
    def test_memory_limits_bound_parallel_compilers(self):
        self.assertEqual(compiler_workers(32, 12000), 12)
        self.assertEqual(compiler_workers(32, 3072), 4)
        self.assertEqual(compiler_workers(2, 900), 1)
        self.assertEqual(compiler_workers(32), 6)

    def test_bootstrap_objects_need_the_same_source_and_abi(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / 'generated.o'
            source.write_bytes(b'compiled content')
            bootstrap = ObjectCache(root/'first', 'abi')
            final = ObjectCache(root/'final', 'abi')
            bootstrap.store('source', source)
            obj, kind = final.lookup_with_bootstrap('source', bootstrap)
            self.assertEqual(kind, 'bootstrap')
            final.prune()
            self.assertEqual(obj.read_bytes(), source.read_bytes())
            self.assertEqual(final.lookup_with_bootstrap('patched', bootstrap), (None, 'compiled'))
            other = ObjectCache(root/'final', 'abi2')
            self.assertEqual(other.lookup_with_bootstrap('source', bootstrap), (None, 'compiled'))
            obj.write_bytes(b'corrupt')
            self.assertEqual(final.lookup_with_bootstrap('source', bootstrap), (None, 'compiled'))
            final.store('source', source)
            self.assertEqual(final.lookup_with_bootstrap('source', bootstrap)[1], 'cached')
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / 'owner').write_bytes(b'LASBUILD3\n')
        (self.root / 'identity').write_bytes(b'LASBUILD3\n' + b'a' * 64 + b'\n')

    def test_reuse_shifted_chunk_only_after_verifying_object_bytes(self):
        obj = self.root / 'main_671.o'
        obj.write_bytes(b'object')
        source = self.root / 'main_668.c'
        source.write_bytes(b'C source')
        receipt = obj.with_suffix('.receipt')
        receipt.write_text(f'LASOBJ1\n{digest(source)}\n{digest(obj)}\n')
        pair = vanilla_index(self.root)[digest(source)]
        self.assertTrue(file_matches(*pair))
        obj.write_bytes(b'broken')
        self.assertFalse(file_matches(*pair))
        receipt.write_text('truncated')
        self.assertEqual(vanilla_index(self.root), {})

    def test_unfinished_base_build_is_never_reused(self):
        (self.root / 'sdk_011.receipt').write_text('LASOBJ1\n' + 'a' * 64 + '\n' + 'b' * 64)
        (self.root / 'in-progress').touch()
        self.assertFalse(vanilla_index(self.root))

    def test_key_binds_abi_cpu_flags_toolchain_and_headers(self):
        compiler = self.root / 'zig'
        for name in ('zig', 'cpu.h', 'simd.h', 'simd_fp.h', 'gamelib.h'):
            (self.root / name).write_text(name)
        def key(flags='v2', game='first'):
            return build_key(compiler, self.root, [flags], game)
        first = key()
        self.assertNotEqual(first, key('v3'))
        self.assertNotEqual(first, key(game='other'))
        compiler.write_bytes(b'upgrade')
        self.assertNotEqual(first, key())
        upgraded = key()
        (self.root / 'cpu.h').write_text('changed')
        self.assertNotEqual(upgraded, key())

    def test_interrupted_compilation_and_cache_corruption(self):
        obj = self.root / 'local.o'
        obj.write_bytes(b'object')
        cache = ObjectCache(self.root / 'objects', 'first')
        cache.store('abc', obj)
        resumed = ObjectCache(cache.directory, 'first')
        self.assertEqual(resumed.lookup('abc').read_bytes(), obj.read_bytes())
        self.assertIsNone(ObjectCache(cache.directory, 'second').lookup('abc'))
        self.assertIsNone(resumed.lookup('def'))
        output, receipt = cache.paths('abc')
        receipt.write_bytes(b'bad')
        self.assertIsNone(resumed.lookup('abc'))
        cache.store('abc', obj)
        output.write_bytes(b'bad')
        self.assertIsNone(resumed.lookup('abc'))
        ObjectCache(cache.directory, 'second').prune()
        self.assertFalse(output.exists())
        self.assertTrue(obj.exists())

    def test_mod_source_copies_are_private_and_must_verify(self):
        src = self.root / 'lumiose_000.c'
        src.write_bytes(b'original')
        cache = self.root / 'cache'
        save_sources(cache, self.root, 'fingerprint')
        dest = self.root / 'restored'
        self.assertFalse(restore_sources(cache, dest, 'wrong'))
        self.assertTrue(restore_sources(cache, dest, 'fingerprint'))
        (dest / src.name).write_bytes(b'patched')
        self.assertEqual((cache / src.name).read_bytes(), b'original')
        (cache / src.name).write_bytes(b'corrupt')
        self.assertFalse(restore_sources(cache, self.root / 'bad', 'fingerprint'))
        self.assertFalse((self.root / 'bad').exists())

    def test_block_diff_equals_word_scan_at_edges_and_random_offsets(self):
        rng = random.Random(42)
        old = rng.randbytes(65572)
        new = bytearray(old)
        for i in [0, 4, 4099, 4100, 65567, 65568] + rng.sample(range(len(old)), 120):
            new[i] ^= 123
        word = lambda data, i: struct.unpack_from('<I', data, i)[0]
        self.assertEqual(list(changed_words(old, new, 4, 65564)),
                         [(i, word(old, i), word(new, i)) for i in range(4, 65568, 4)
                          if word(old, i) != word(new, i)])
        with self.assertRaises(ValueError):
            list(changed_words(old, new, 4, len(old)))
