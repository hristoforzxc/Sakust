"""Test whether page offsets explain a large-write gap on Linux. Keep trial builds separate from language comparisons."""
from pathlib import Path
import hashlib, json, subprocess, sys, platform, tempfile
from statistics import median
import roundtrip as rt

RECV='int n = (int)recv(e->fd, data + used, capacity - used, 0);'
SEND='int n = (int)send(e->fd, src, (size_t)chunk, MSG_NOSIGNAL);'

def replace(s,before,after):
    assert s.count(before)==1,before
    return s.replace(before,after)

def variants(s):
    yield 'original',s
    for offset in (0,16,32,64,96,128,256,2048):
        # Fixed arrays in this program never resize in place or transfer
        # their payload. Compare offsets within the same page-aligned block.
        yield 'p'+str(offset), replace(s,'sk_array *array = (sk_array *)malloc(prefix + (compact ? bytes : 0));',f"""sk_array *array = NULL;
    if (element_size == 1 && bytes > 65536) {{
        compact = true;
        prefix = 4096 + {offset};
        void *base = NULL;
        if (posix_memalign(&base,4096,prefix+bytes)==0) array=base;
    }} else array = (sk_array *)malloc(prefix + (compact ? bytes : 0));""")
    yield 'gather', replace(s,SEND,"""struct iovec vec[2] = {{(void *)src, (size_t)chunk}, {NULL, 0}};
        if (chunk > 5) {vec[0].iov_len=5; vec[1].iov_base=(void *)(src+5); vec[1].iov_len=(size_t)chunk-5;}
        struct msghdr msg = {0}; msg.msg_iov=vec; msg.msg_iovlen=chunk>5 ? 2 : 1;
        int n = (int)sendmsg(e->fd, &msg, MSG_NOSIGNAL);""")
    yield 'sysread',replace(s,RECV,'int n = (int)read(e->fd, data + used, capacity - used);')
    yield 'window16',replace(s,'int64_t sk_tmp_4 = INT64_C(65536);','int64_t sk_tmp_4 = INT64_C(16384);')

def compile_servers(folder,check=False):
    path=folder/'original.c';rt.emitted(rt.ROOT,path,rt.NET/'serve.sak')
    code=path.read_text('ascii');progs={}
    for name,src in variants(code):
        binary=folder/name;source=folder/(name+'.c');source.write_bytes(src.encode('ascii'))
        if check:continue
        subprocess.run(['cc',source,*rt.options('Sakust','linux'),'-o',binary],check=True)
        rt.check_protocol(binary)
        progs[name]=binary
    path=folder/'channel.c';rt.emitted(rt.ROOT,path,rt.NET/'channel.sak')
    if check:return
    subprocess.run(['cc',path,*rt.options('Sakust','linux'),'-o',folder/'channel'],check=True)
    tool=Path('rattle-bin').resolve(strict=True);upstream=Path('upstream').resolve(strict=True)
    assert rt.digest(tool)==rt.RATTLE_SHA
    subprocess.run(['bash',rt.DRIVER,tool,upstream,rt.NET/'serve.rs',folder/'rattle'],check=True,timeout=300)
    subprocess.run(['rustc',*rt.options('Rust release','linux'),rt.NET/'serve.rs','-o',folder/'rust'],check=True)
    for name in ['channel','rust','rattle']:
        progs[name]=folder/name;rt.check_protocol(folder/name)
    return progs

def evaluate(folder):
    progs=compile_servers(folder);names=list(progs);cpu=rt.cpu_pair()
    client=folder/'client';subprocess.run(['c++',rt.NET/'client.cpp',*rt.options('client','linux'),'-o',client],check=True)
    output={'host':rt.cpu_name(),'arch':platform.machine(),'pair':cpu,'client':rt.digest(client),
            'programs':{k:rt.digest(v) for k,v in progs.items()},'cases':{}}
    print('::notice::'+str((output['host'],cpu)),flush=True)
    for size in (262144,196613,393191,1048576):
        case=(1,50331648//size,1,size,0)
        order=rt.schedule(names,2*len(names) if size==262144 else 10)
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