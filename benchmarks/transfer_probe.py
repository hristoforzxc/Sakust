"""Isolate the large-write path on Linux. Keep trial builds separate from language comparisons."""
from pathlib import Path
import hashlib, json, os, subprocess, sys, platform, tempfile
from statistics import median
import roundtrip as rt

RECV='int n = (int)recv(e->fd, data + used, capacity - used, 0);'
SEND='int n = (int)send(e->fd, src, (size_t)chunk, MSG_NOSIGNAL);'
ALLOC='array->data = bytes ? (unsigned char *)malloc(bytes) : NULL;'
OPT='int flag = enabled;'

def replace(s,before,after):
    assert s.count(before)==1,before
    return s.replace(before,after)

def variants(s):
    yield 'original',s
    yield 'sysread',replace(s,RECV,'int n = (int)read(e->fd, data + used, capacity - used);')
    yield 'read64',replace(s,RECV,'int n = (int)recv(e->fd, data + used, sk_min(capacity - used, 65536), 0);')
    yield 'msg',replace(s,SEND,'''struct iovec vec = {(void *)src, (size_t)chunk};
        struct msghdr msg = {0}; msg.msg_iov=&vec; msg.msg_iovlen=1;
        int n = (int)sendmsg(e->fd, &msg, MSG_NOSIGNAL);''')
    for size in (32768,65536,131072):
        yield 'write'+str(size//1024),replace(s,SEND,f'''if (chunk > {size}) chunk={size};
        int n = (int)send(e->fd, src, (size_t)chunk, MSG_NOSIGNAL);''')
    for size in (64,4096):
        yield 'align'+str(size),replace(s,ALLOC,f'''if (bytes < 65536) {{ {ALLOC} }}
        else {{ void *memory = NULL; if (posix_memalign(&memory,{size},bytes) != 0) memory=NULL; array->data=memory; }}''')
    for size in (128,512):
        yield 'rx'+str(size),replace(s,OPT,OPT+f'''
    int target={size}*1024;
    if (setsockopt(e->fd,SOL_SOCKET,SO_RCVBUF,&target,sizeof(target))) abort();''')
    yield 'tx512',replace(s,OPT,OPT+'''
    int target=524288;
    if (setsockopt(e->fd,SOL_SOCKET,SO_SNDBUF,&target,sizeof(target))) abort();''')

def compile_servers(folder,check=False):
    path=folder/'original.c';rt.emitted(rt.ROOT,path,rt.NET/'serve.sak')
    code=path.read_text('ascii');progs={}
    for name,src in variants(code):
        binary=folder/name;source=folder/(name+'.c');source.write_bytes(src.encode('ascii'))
        if check:continue
        subprocess.run(['cc',source,*rt.options('Sakust','linux'),'-o',binary],check=True)
        rt.check_protocol(binary)
        progs[name]=binary
    return progs

def evaluate(folder):
    progs=compile_servers(folder);names=list(progs);cpu=rt.cpu_pair()
    client=folder/'client';subprocess.run(['c++',rt.NET/'client.cpp',*rt.options('client','linux'),'-o',client],check=True)
    output={'host':rt.cpu_name(),'arch':platform.machine(),'pair':cpu,'client':rt.digest(client),
            'programs':{k:rt.digest(v) for k,v in progs.items()},'cases':{}}
    print('::notice::'+str((output['host'],cpu)),flush=True)
    for size in (262144,131027,524288,1048576):
        case=(1,50331648//size,1,size,0)
        order=rt.schedule(names,2*len(names) if size==262144 else 8)
        samples={k:[] for k in names};audit={}
        for i,seq in enumerate(rt.schedule(names,2)+order,-2):
            for pos,name in enumerate(seq):
                row,data,check=rt.trial(progs[name],client,case,capture=i==-2,pair=cpu)
                if i==-2:audit[name]=check
                if i>=0:samples[name].append(dict(slot=pos,round=i,**row))
        assert all(x==audit[names[0]] for x in audit.values())
        output['cases'][size]=dict(info=rt.oracle(case),audit=audit,order=order,samples=samples)
        rows=[]
        for name,values in samples.items():
            stats=[round(median(r[key] for r in values)/div,3) for key,div in [('wall_ns',1e6),('cpu_ns',1e6),('p50_ns',1000),('p99_ns',1000),('peak_rss_bytes',1024)]]
            rows.append(name+' '+' '.join(map(str,stats)))
        print(f'::notice::{size} bytes n={len(order)} wall_ms cpu_ms p50_us p99_us peak_KiB | '+' | '.join(rows),flush=True)
    raw=(json.dumps(output,indent=2)+'\n').encode();Path('transfer.json').write_bytes(raw)
    print('::notice::SHA-256 '+hashlib.sha256(raw).hexdigest(),flush=True)

if __name__=='__main__':
    if sys.argv[1:]:
        assert sys.argv[1]=='--emit';folder=Path(sys.argv[2]).resolve();folder.mkdir(exist_ok=True);compile_servers(folder,True)
    else:
        with tempfile.TemporaryDirectory() as d:evaluate(Path(d))