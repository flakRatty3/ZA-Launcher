"""Prepare Gym League from the player's installed 2.0.2 resources."""
import ctypes
import hashlib
import json
import mmap
import os
import stat
import struct
import tempfile
import zlib
from contextlib import contextmanager
from pathlib import Path

DELTA_SHA256='81c78a8fc341609c3383f6138d0248f237ac07f027c58222adaf2ff7d664d761'

def digest(data):
    return hashlib.sha256(data).hexdigest()

@contextmanager
def originals(install,game):
    from game_ui_font import archive_from_image
    from game_ui_models import fnv64,index_from_image,read_members
    from game_ui_model_catalog import resource_pack
    libs=[install/'zaprompts'/sub/name for sub in ('_internal','')
          for name in ('ooz.dll','libooz.so','libooz.dylib')]
    library=next((lib for lib in libs if lib.is_file()),None)
    if library is None:raise RuntimeError('Missing game resource reader')
    ooz=ctypes.CDLL(str(library))
    ooz.ooz_decompress.argtypes=[ctypes.c_char_p,ctypes.c_size_t,ctypes.c_char_p,ctypes.c_size_t]
    folder=game/'romfs/arc'
    split=(folder/'data.trpfs').is_file()
    with (folder/'data.trpfs' if split else game/'romfs.bin').open('rb') as file:
        with mmap.mmap(file.fileno(),0,access=mmap.ACCESS_READ) as image:
            view=memoryview(image)
            idx=(folder/'data.trpfd').read_bytes() if split else bytes(index_from_image(view))
            pack=view[:] if split else archive_from_image(view)
            try:
                def read(path):
                    for h,data in read_members(pack,resource_pack(idx,path),ooz):
                        if h==fnv64(path):return data
                    raise ValueError('Missing gym source '+path)
                yield read
            finally:
                pack.release()
                view.release()

def apply(src,ops,size):
    out=bytearray()
    pos=0
    while pos<len(ops):
        n,start,count=struct.unpack_from('<III',ops,pos)
        pos+=12
        if start+count>len(src) or pos+n>len(ops) or len(out)+n+count>size:
            raise ValueError('Bad gym resource span')
        out.extend(ops[pos:pos+n])
        out.extend(src[start:start+count])
        pos+=n
    if len(out)!=size:raise ValueError('Incomplete gym resource')
    return out

def inventory(root, expected):
    """Hash only expected, bounded regular files. Never follow links or junctions."""
    directories = {key[:i] for key in expected for i, char in enumerate(key) if char == '/'}
    found = {}

    def visit(folder, prefix):
        with os.scandir(folder) as children:
            for child in children:
                name = prefix + child.name
                info = child.stat(follow_symlinks=False)
                if getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                    raise ValueError('Unexpected link in Gym League resources')
                if name in directories and stat.S_ISDIR(info.st_mode):
                    visit(child.path, name + '/')
                elif name in expected and stat.S_ISREG(info.st_mode):
                    if info.st_size != expected[name][0]:
                        found[name] = None
                    else:
                        with open(child.path, 'rb') as stream:
                            found[name] = (info.st_size, hashlib.file_digest(stream, 'sha256').hexdigest())
                else:
                    raise ValueError('Unexpected file in Gym League resources')

    visit(root, '')
    return found

def prepare(install,game):
    return prepare_with_manifest(install,game)[0]

def prepare_with_manifest(install,game):
    delta=Path(__file__).with_name('league.v1.delta').read_bytes()
    if digest(delta)!=DELTA_SHA256:raise ValueError('Gym League package mismatch')
    header,body=zlib.decompress(delta).split(b'\n',1)
    entries=json.loads(header)
    if len(entries)!=76:raise ValueError('Incomplete gym package')
    expected = {name:(entry[4],entry[1]) for name,entry in entries.items()}
    relative='save/sdcard/lumiose/league/v1/romfs'
    dest=install/relative
    if dest.resolve()!=install.resolve()/relative:
        raise ValueError('Redirected gym resource directory')
    if dest.exists():
        if inventory(dest, expected) != expected:
            raise ValueError('Gym League installation incomplete. Repair the v1 assets.')
        return dest,expected
    dest.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as folder, originals(install,game) as read:
        root=Path(folder)/'romfs'
        for name,(before,after,start,n,size) in entries.items():
            path=root/name
            if root.resolve() not in path.resolve().parents:raise ValueError('Invalid asset path')
            src=read(name)
            if digest(src)!=before:raise ValueError('Gym League requires the original 2.0.2 game assets')
            result=apply(src,body[start:start+n],size)
            if digest(result)!=after:raise ValueError('Gym League verification failed')
            path.parent.mkdir(parents=True,exist_ok=True)
            path.write_bytes(result)
        root.rename(dest)
    return dest,expected
