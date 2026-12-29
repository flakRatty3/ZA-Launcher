"""Exercise the exact local translation with an empty menu source and a good one.
No game code or save is distributed with this test."""
import argparse
from pathlib import Path
import subprocess
import tempfile
import sys
sys.path.insert(0,str(Path(__file__).resolve().parent/'lumiose'))
from animation_safety import FUNCTION,guard_routine

STUBS=r'''
#include <stdint.h>
#include <assert.h>
#include <stdio.h>
#include <setjmp.h>
#include <stdlib.h>
typedef struct { uint64_t x[32], sp,pc; } Cpu;
static jmp_buf fault;
static uint64_t address;
static uint64_t load(uint64_t a) {
    if(a < 4096){address=a;longjmp(fault,1);}
    return *(uint64_t*)a;
}
#define FN_ENTER(x) ((void)0)
#define LD64(a) load(a)
#define LD32(a) (*(uint32_t*)(a))
#define LD8(a) (*(uint8_t*)(a))
#define ST64(a,b) (*(uint64_t*)(a)=(b))
#define ST8(a,b) (*(uint8_t*)(a)=(b))
#define COND_EQ(c) 0
#define COND_NE(c) 1
#define ROR64(x,y) ((x)>>(y))
#define ldx16(...) (abort(),0)
#define ldx32(...) (abort(),0)
#define stx16(...) (abort(),0)
#define stx32(...) (abort(),0)
#define logic32(...) (abort(),0)
#define subs32(...) (abort(),0)
#define rt_dispatch(...) abort()
#define rt_udf(...) abort()
#define f_7000006460(...) abort()
#define f_7000095a40(...) abort()
#define f_7000fa8b50(...) abort()
#define f_7003160640(...) abort()
'''
TEST=r'''
int main() {
    static Cpu c={0};
    static uint64_t stack[64]={0}, obj[128]={0}, source[32]={0}, owner=123, ref=0;
    c.sp=(uintptr_t)&stack[32]; c.x[29]=55; c.x[30]=0x7000fadae0ull;
    c.x[0]=(uintptr_t)obj; c.x[1]=(uintptr_t)&owner; c.x[2]=(uintptr_t)&ref;
    if (!setjmp(fault)) {original(&c); abort();}
    assert(address==0xa8);
    c.sp=(uintptr_t)&stack[32]; c.x[29]=55;
    c.x[0]=(uintptr_t)obj; c.x[1]=(uintptr_t)&owner; c.x[2]=(uintptr_t)&ref;
    if (setjmp(fault)) abort();
    guarded(&c);
    assert(c.sp==(uintptr_t)&stack[32] && c.x[29]==55 && c.x[30]==0x7000fadae0ull);
    assert(!ref && owner==123);
    for(int i=0;i<128;i++) assert(!obj[i]);
    source[21]=110;source[22]=211;source[23]=312;ref=(uintptr_t)&source[0];
    guarded(&c);
    assert(obj[58]==110 && obj[59]==211 && obj[60]==312);
    assert(c.sp==(uintptr_t)&stack[32] && c.x[29]==55 && c.x[30]==0x7000fadae0ull);
    puts("Reproduced 0xa8, null callback returned with ownership and stack intact, valid input still applied.");
}
'''
def main():
    p=argparse.ArgumentParser()
    p.add_argument('unit',type=Path)
    p.add_argument('--zig',type=Path)
    a=p.parse_args()
    raw=next(m[0] for m in FUNCTION.finditer(a.unit.read_text(encoding='utf8')) if m[1]=='0fa8930')
    try:
        guard_routine('0fa8930',raw+' ')
    except RuntimeError:
        pass
    else:
        raise ValueError('Unknown translation was accepted')
    out=guard_routine('0fa8930',raw)
    with tempfile.TemporaryDirectory() as temp:
        f=Path(temp)/'callback.c'
        exe=f.with_suffix('.exe')
        f.write_text(STUBS+raw.replace('void f_7000fa8930(', 'void original(')+'\n'+
                     out.replace('void f_7000fa8930(', 'void guarded(')+'\n'+TEST,encoding='utf8')
        cmd=([a.zig,'cc','-O1',str(f),'-o',str(exe)] if a.zig else
             ['cl.exe','/nologo','/TC','/std:c11','/O1',str(f),'/Fe:'+str(exe)])
        subprocess.run(cmd,cwd=temp,check=True)
        subprocess.run([str(exe)],check=True)

if __name__=='__main__':
    main()
