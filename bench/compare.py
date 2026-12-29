"""Public RC13 Delivery 1 comparison. Python 3.10+ on 64-bit Windows."""
import ctypes as c, hashlib, json, os, platform, shutil, statistics, subprocess as sp
import sys, time, traceback, zipfile, re, itertools
from pathlib import Path
from collections import Counter
from pins import PINS
import tempfile
repo=Path(__file__).resolve().parents[1]
if __name__=='__main__':
    base=Path(tempfile.mkdtemp(prefix="rc13-",dir=repo.parent))
    print("Local run directory",base,flush=True)
    shutil.copyfile(repo/'WORKLOADS.md',base/'WORKLOADS.md')
    e=base/'return'
    e.mkdir(exist_ok=True)
    roots={'ChatGPT':base/'A'/'RC13','Claude':base/'B'/'RC13_Claude'}
packages=PINS
py=sys.executable
report={'packages':packages,'gates':{},'trials':[],'failures':[],'python':sys.version,'machine':platform.machine(),'cores':os.cpu_count(),'platform':platform.platform(),'started_utc':time.strftime('%Y-%m-%dT%H:%M:%SZ',time.gmtime())}
def sha(p):
    h=hashlib.sha256()
    with p.open('rb') as f:
        for b in iter(lambda:f.read(1048576),b''):h.update(b)
    return h.hexdigest()
def save():
    (e/'summary.json').write_text(json.dumps(report,indent=2),encoding='utf8')
def log(x):
    print(x,flush=True)
    with (e/'progress.txt').open('a',encoding='utf8') as f:print(x,file=f)
def require(ok,msg):
    if not ok:raise RuntimeError(msg)
def gate(label,fn):
    log('[START] '+label)
    t=time.monotonic()
    try:
        value=fn()
        status='PASS'
    except Exception:
        status='FAIL'
        report['failures'].append(label)
        log(traceback.format_exc())
        value=None
    report['gates'][label]={'status':status,'seconds':round(time.monotonic()-t,3)}
    save()
    log(f'[{status}] {label} {time.monotonic()-t:.2f}s')
    return value if status=='PASS' else False
def command(name,label,*args):
    root=roots[name]
    path=e/(label+'.txt')
    with path.open('wb') as f:
        proc=sp.Popen([py,'-u',*args],cwd=root,stdout=f,stderr=sp.STDOUT)
        try:
            while True:
                try:rc=proc.wait(15);break
                except sp.TimeoutExpired:
                    with path.open('rb') as r:
                        r.seek(max(0,path.stat().st_size-500))
                        lines=r.read().decode('utf8','replace').splitlines()
                    log('[RUNNING] '+label+' '+(lines[-1][-200:] if lines else ''))
        except BaseException:
            proc.kill();proc.wait();raise
    tail=path.read_text(encoding='utf8',errors='replace')[-650:]
    log(tail)
    require(rc==0,f'{label} exit {rc}')
    return True
def prepare(name):
    commit=PINS[name]
    p=base/(name+'.zip')
    sp.run(['git','archive','--format=zip','--output',str(p),commit],cwd=repo,check=True)
    with zipfile.ZipFile(p) as z:
        require(z.testzip() is None,'Source CRC failed')
        z.extractall(roots[name])
    return True
def build(name):
    command(name,name+'_start','start.py')
    if name=='Claude':command(name,'Claude_batch_tests','-m','unittest','discover','-s','tests','-v')
    folder=roots[name]/'target'/'release'
    binaries={f.name:sha(f) for f in folder.glob('*.exe')}
    require(('rc13-kernel.exe' if name=='ChatGPT' else 'rc13-batch.exe') in binaries,'Release executable missing')
    report[name+'_binaries']=binaries
    return True
def inputs(full):
    jobs=base/'jobs'
    command('Claude','generate','-m','rc13.workloads',str(jobs))
    specs=re.findall(r'^\| (W[123]_\w+) .*?`([a-f0-9]{64})`.*?`([a-f0-9]{64})`', (base/'WORKLOADS.md').read_text(encoding='utf8'),re.M)
    require(len(specs)==3,'Missing workload definitions')
    bench=jobs/'paired.jsonl'
    with bench.open('wb') as f:
        for name,digest,_ in specs:
            p=jobs/(name+'.jsonl')
            require(sha(p)==digest,'Workload mismatch '+name)
            with p.open('rb') as src:
                for line in itertools.islice(src,24000 if full else 400):f.write(line)
    if full:
        data=bench.read_bytes()
        with bench.open('ab') as f:
            for _ in range(3):f.write(data)
    report.update(workloads=specs,input_sha256=sha(bench),jobs=288000 if full else 1200)
    return bench
def oracle(bench):
    # Use Claude's separate oracle, then reconcile all answers with published hashes.
    source=base/'oracle.in';dest=base/'oracle.out'
    with source.open('w',encoding='ascii') as f:
        for name,_,_ in report['workloads']:
            with (bench.parent/(name+'.jsonl')).open('rb') as inp:
                for line in itertools.islice(inp,0,None,4):
                    j=json.loads(line)
                    print(j['n'],len(j['edges']),*(x for pair in j['edges'] for x in pair),file=f)
    with source.open('rb') as fi,dest.open('wb') as fo:
        sp.run([str(roots['Claude']/'target/release/rc13-oracle.exe')],stdin=fi,stdout=fo,check=True,timeout=600)
    maxima=list(map(int,dest.read_text().split()))
    require(len(maxima)==18000,'Oracle count mismatch')
    expected={}
    for i,(name,_,digest) in enumerate(report['workloads']):
        h=hashlib.sha256()
        with (bench.parent/(name+'.jsonl')).open('rb') as inp:
            for idx,line in enumerate(inp):
                j=json.loads(line)
                s='FOUND' if j['k']<=maxima[6000*i+idx//4] else 'EXHAUSTED'
                expected[j['id']]=s
                h.update((j['id']+' '+s+'\n').encode())
        require(h.hexdigest()==digest,'Status hash mismatch '+name)
        log('[PASS] '+name+' reference status SHA-256')
    return expected
def validate(bench,out,expected):
    counts=Counter();nodes=0;wrong=0;examples=[]
    with bench.open('rb') as src,out.open('rb') as dst:
        for idx,(a,b) in enumerate(itertools.zip_longest(src,dst),1):
            require(a and b,'Line count mismatch')
            j=json.loads(a);r=json.loads(b)
            require(set(r)=={'id','status','nodes','witness'} and r['id']==j['id'],f'Order/schema {idx}')
            s=r['status'];w=r['witness'];m=r['nodes']
            require(type(m) is int and 0<=m<=j['budget'],f'Node count {idx}')
            counts[s]+=1;nodes+=m
            valid=(s==expected[j['id']] or (s=='HOLD_BUDGET' and m==j['budget']))
            if s=='FOUND':
                n=j['n']
                valid=valid and type(w) is int and 0<=w<1<<n and w.bit_count()==j['k']
                if valid:
                    adj=[0]*n
                    for u,v in j['edges']:adj[u]|=1<<v;adj[v]|=1<<u
                    for u,v in j['edges']:
                        if (w>>u)&1 and (w>>v)&1:
                            common=adj[u]&adj[v]
                            if not common or common&w:valid=False;break
            else:valid=valid and w is None
            if not valid:
                wrong+=1
                if len(examples)<10:examples.append([idx,r,expected[j['id']]])
    require(sum(counts.values())==report['jobs'],'Missing jobs')
    return dict(counts=dict(counts),wrong=wrong,examples=examples,nodes=nodes,solved=counts['FOUND']+counts['EXHAUSTED']-wrong)
def measure(root,bench,out,n,limit):
    # Fresh Windows job object per trial. Assign the suspended Python CLI before
    # any descendants can start. PeakJobMemoryUsed measures committed bytes.
    import _winapi as win
    from ctypes import wintypes as w
    k=c.WinDLL('kernel32',use_last_error=True)
    H=w.HANDLE;D=w.DWORD;P=c.c_void_p
    def api(name,ret,*args):
        fn=getattr(k,name);fn.restype=ret;fn.argtypes=args;return fn
    create=api('CreateJobObjectW',H,P,w.LPCWSTR)
    assign=api('AssignProcessToJobObject',w.BOOL,H,H)
    query=api('QueryInformationJobObject',w.BOOL,H,c.c_int,P,D,P)
    resume=api('ResumeThread',D,H)
    kill=api('TerminateJobObject',w.BOOL,H,w.UINT)
    setinfo=api('SetInformationJobObject',w.BOOL,H,c.c_int,P,D)
    def ok(x):
        if not x:raise c.WinError(c.get_last_error())
    class Limits(c.Structure):
        _fields_=[('proc_time',c.c_int64),('job_time',c.c_int64),('flags',D),('minws',c.c_size_t),('maxws',c.c_size_t),('active',D),('affinity',c.c_size_t),('priority',D),('scheduling',D)]
    class Ext(c.Structure):
        _fields_=[('limits',Limits),('io',c.c_uint64*6),('process_limit',c.c_size_t),('job_limit',c.c_size_t),('peak_process',c.c_size_t),('peak_job',c.c_size_t)]
    class Accounting(c.Structure):
        _fields_=[('user',c.c_int64),('kernel',c.c_int64),('u',c.c_int64),('k',c.c_int64),('faults',D),('total',D),('active',D),('terminated',D)]
    job=create(None,None);ok(job)
    hp=ht=None
    try:
        info=Ext();info.limits.flags=0x2000
        ok(setinfo(job,9,c.byref(info),c.sizeof(info)))
        argv=[py,'-m','rc13','run','--input',str(bench),'--output',str(out),'--threads',str(n)]
        start=time.perf_counter()
        hp,ht,_,_=win.CreateProcess(py,sp.list2cmdline(argv),None,None,False,4,None,str(root),sp.STARTUPINFO())
        if not assign(job,hp):
            err=c.get_last_error();win.TerminateProcess(hp,1);raise c.WinError(err)
        ok(resume(ht)!=0xffffffff)
        while win.WaitForSingleObject(hp,10000)==258:
            elapsed=time.perf_counter()-start
            log(f'  running {elapsed:.0f}s')
            if elapsed>=limit:
                kill(job,124);raise TimeoutError(f'{limit}s per-trial ceiling')
        wall=time.perf_counter()-start
        rc=win.GetExitCodeProcess(hp)
        acc=Accounting()
        ok(query(job,1,c.byref(acc),c.sizeof(acc),None))
        ok(query(job,9,c.byref(info),c.sizeof(info),None))
        require(rc==0,f'CLI exit {rc}')
        require(acc.total>=2,'Native child missing from job accounting')
        return dict(wall_s=wall,cpu_s=(acc.user+acc.kernel)/1e7,peak_commit_mib=info.peak_job/1048576,processes=acc.total,read_bytes=info.io[3],write_bytes=info.io[4])
    finally:
        for h in (ht,hp,job):
            if h:win.CloseHandle(h)
def compare(bench,expected,ready,full):
    seen={};scores={};blocked=set()
    plan=[(name,1,r) for r in range(1,6) for name in (['ChatGPT','Claude'] if r%2 else ['Claude','ChatGPT'])]
    plan += [('Claude',4,r) for r in range(1,6)]
    report['medians']=scores
    for name,n,r in plan:
        key=f'{name}_{n}t'
        if not ready[name] or key in blocked:continue
        out=roots[name]/'result.jsonl'
        label=f'{key}_run{r}'
        def trial():
            require(sha(bench)==report['input_sha256'],'Input changed')
            out.unlink(missing_ok=True)
            rec=measure(roots[name],bench,out,n,3600 if full else 300)
            digest=sha(out)
            if key not in seen:
                checks=validate(bench,out,expected)
                seen[key]=(digest,checks)
                shutil.copyfile(out,e/(key+'.jsonl'))
            else:
                require(digest==seen[key][0],'Non-deterministic repeated results')
                checks=seen[key][1]
            rec.update(checks,group=key,repeat=r,output_sha256=digest)
            report['trials'].append(rec)
            log(f"{key} wall={rec['wall_s']:.4f}s CPU={rec['cpu_s']:.3f}s peak commit={rec['peak_commit_mib']:.2f}MiB counts={checks['counts']} wrong={checks['wrong']}")
            require(checks['wrong']==0,'Incorrect results')
            if n==4 and 'Claude_1t' in seen:require(digest==seen['Claude_1t'][0],'Claude serial/parallel mismatch')
            if r==5:
                rows=[t for t in report['trials'] if t['group']==key]
                scores[key]={k:statistics.median(t[k] for t in rows) for k in ['wall_s','cpu_s','peak_commit_mib','solved','nodes']}
                scores[key]['max_commit_mib']=max(t['peak_commit_mib'] for t in rows)
            return True
        if not gate(label,trial):blocked.add(key)
    log('MEDIANS '+json.dumps(scores,indent=2))
def main():
    full='--full' in sys.argv
    report['measurement']='Windows job object: peak committed bytes, kernel + user CPU, process tree IO. Serial pair alternating, 5 trials per group.'
    report['mode']='full' if full else 'balanced sample'
    require(os.name=='nt' and c.sizeof(c.c_void_p)==8,'Use 64-bit Windows Python')
    for key in ('PYTHONPATH','PYTHONHOME','CARGO_TARGET_DIR','CARGO_BUILD_TARGET','PYTHONSAFEPATH'):
        os.environ.pop(key,None)
    os.environ.update(PYTHONUTF8='1',PYTHONNOUSERSITE='1')
    for cmd in [['rustc','-vV'],['cargo','--version']]:
        report[cmd[0]]=sp.check_output(cmd,text=True);log(report[cmd[0]])
    require('host: aarch64-pc-windows-msvc' in report['rustc'],'Expected native Windows ARM64 Rust')
    ready={}
    for name in roots:
        ready[name]=gate(name+'_extract',lambda:prepare(name)) and gate(name+'_build',lambda:build(name))
    if ready['ChatGPT']:
        def profile():
            command('ChatGPT','ChatGPT_profile','profile_batch.py')
            require('BENCHMARK EXACT EQUIVALENCE PASS' in (e/'ChatGPT_profile.txt').read_text(encoding='utf8',errors='replace'),'Profile equivalence missing')
            return True
        gate('ChatGPT_profile',profile)
    if ready['Claude']:
        bench=gate('input_hashes',lambda:inputs(full))
        if bench:
            expected=gate('oracle_hashes',lambda:oracle(bench))
            if expected:compare(bench,expected,ready,full)
        gate('Claude_sprint',lambda:command('Claude','Claude_sprint','sprint.py'))
        for p in (roots['Claude']/'audit').glob('*.zip'):shutil.copy2(p,e/p.name)
    else:log('Shared tests blocked because workload generator and oracle build are unavailable.')
    for name,root in roots.items():
        for f in (root/'evidence').glob('*.json'):shutil.copy2(f,e/(name+'_'+f.name))
    require(len(report.get('medians',{}))==3,'Incomplete benchmark groups')
    require(not report['failures'],'One or more gates failed')
if __name__=='__main__':
    report['status']='INCOMPLETE'
    try:
        main()
        report['status']='PASS'
    except BaseException:
        log(traceback.format_exc())
    finally:
        log('FINAL '+report['status']+' | Holds count as unsolved. ChatGPT four-worker mode unsupported.')
        save()
        shutil.copy2(__file__,e/'compare.py')
        shutil.copy2(repo/'bench/pins.py',e/'pins.py')
        shutil.copy2(base/'WORKLOADS.md',e/'WORKLOADS.md')
        (e/'SHA256SUMS.txt').write_text(''.join(sha(p)+'  '+p.name+'\n' for p in sorted(e.iterdir()) if p.is_file()),encoding='utf8')
        dest=base/'PRIVATE_RC13_D1_RESULTS.zip'
        shutil.make_archive(str(dest.with_suffix('')),'zip',e)
        with zipfile.ZipFile(dest) as z:require(z.testzip() is None,'Return ZIP CRC failed')
        print('RETURN',dest,flush=True)
    sys.exit(0 if report['status']=='PASS' else 1)
