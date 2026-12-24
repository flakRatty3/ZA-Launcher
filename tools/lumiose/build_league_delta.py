from pathlib import Path
import hashlib, json, zlib, struct, sys

def diff(original, result):
    # Encode original-file references at arbitrary target offsets. Only new spans
    # go in the literal buffer. Dictionary memory is bounded by source size / 8.
    lookup={original[n:n+12]:n for n in range(0,len(original)-11,8)}
    at=start=0
    ops=bytearray()
    while at+12<=len(result):
        match=lookup.get(result[at:at+12])
        if match is None:
            at+=1
            continue
        left=at
        while left>start and match and result[left-1]==original[match-1]:
            left-=1
            match-=1
        end=at+12
        limit=min(len(result),left+len(original)-match)
        while end+1024<=limit and result[end:end+1024]==original[match+end-left:match+end-left+1024]:end+=1024
        while end<limit and result[end]==original[match+end-left]:end+=1
        ops.extend(struct.pack('<III',left-start,match,end-left))
        ops.extend(result[start:left])
        start=at=end
    if start<len(result):
        ops.extend(struct.pack('<III',len(result)-start,0,0))
        ops.extend(result[start:])
    return ops

def build(folder,read,dest):
    entries={}
    stream=bytearray()
    for path in sorted(folder.rglob('*')):
        if not path.is_file():continue
        name=path.relative_to(folder).as_posix()
        src=read(name)
        dst=path.read_bytes()
        ops=diff(src,dst)
        entries[name]=[hashlib.sha256(src).hexdigest(),hashlib.sha256(dst).hexdigest(),len(stream),len(ops),len(dst)]
        stream.extend(ops)
    if len(entries)!=76:raise ValueError('Incomplete Gym League source')
    dest.write_bytes(zlib.compress(json.dumps(entries).encode()+b'\n'+stream,9))

if __name__=='__main__':
    from league_assets import originals
    install,game,assets=map(Path,sys.argv[1:])
    with originals(install,game) as read:
        build(assets,read,Path(__file__).with_name('league.v1.delta'))
