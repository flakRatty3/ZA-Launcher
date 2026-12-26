"""Build the Windows gym companion with the actual Z-A party reader and League tables."""
from pathlib import Path
import subprocess,tempfile,sys

def build(compiler,destination):
    root=Path(__file__).resolve().parents[2]
    src=(root/'runtime/ui/launcher.mm').read_text(encoding='utf-8')
    reader=src[src.index('struct PartyMon {'):src.index('// The icons: the game',src.index('struct PartyMon {'))]
    base=src[src.index('    party_load();\n    league::base=0;'):]
    base=base[:base.index('    settings_save();')]
    with tempfile.TemporaryDirectory() as tmp:
        unit=Path(tmp)/'city.cpp'
        unit.write_text(r"""
#include <cstdlib>
#include <ctime>
#include <cstdio>
#include <cstring>
#include <cstdint>
#include <io.h>
#include <fcntl.h>
#include "league.hpp"
static void rt_launcher_log(const char *,...) {}
static time_t g_save_time;
static int party_model(int s){return s;}
"""+reader+"\nint main(){\n"+base+r"""
    // The host delivers the game index over a bounded binary pipe.
    _setmode(_fileno(stdin),_O_BINARY);
    _setmode(_fileno(stdout),_O_BINARY);
    if(!league::base) return 10;
    uint32_t size=0;
    if(fread(&size,sizeof(size),1,stdin)!=1 || !size || size>(32u<<20))return 11;
    std::vector<uint8_t> index(size);
    if(fread(index.data(),1,size,stdin)!=size || !league_prepare(index.data(),size))return 12;
    auto bytes=league_team(league::TeamPath,league::team.size());
    if(!bytes || fputc(league::base,stdout)==EOF)return 13;
    return fwrite(bytes,1,league::team.size(),stdout)==league::team.size()?0:14;
}
""",encoding='utf-8')
        subprocess.run([compiler,'-std=c++17','-O2','-static','-s','-I',root/'runtime',unit,'-o',destination],check=True)
if __name__=='__main__':build(*sys.argv[1:])
