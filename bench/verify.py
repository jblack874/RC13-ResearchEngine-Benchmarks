"""Read-only reconciliation of an existing Windows run with public Git objects."""
import sys, json, subprocess, hashlib, zipfile, io, statistics, traceback, itertools
from pathlib import Path
from collections import Counter
from pins import PINS, BASELINE
repo=Path(__file__).resolve().parents[1]
def git(*args):
    return subprocess.check_output(['git',*args],cwd=repo)
def require(ok,msg):
    if not ok:raise ValueError(msg)
def digest(b):return hashlib.sha256(b).hexdigest()
def filehash(p):
    h=hashlib.sha256()
    with p.open('rb') as f:
        for b in iter(lambda:f.read(1048576),b''):h.update(b)
    return h.hexdigest()
def manifest(z,filename):
    paths=z.namelist()
    require(len(set(paths))==len(paths) and z.testzip() is None,'Duplicate or corrupt ZIP entries')
    seen=set()
    for row in z.read(filename).decode().splitlines():
        h,k=row.split('  ',1)
        require(k not in seen and k!=filename and digest(z.read(k))==h,'Checksum mismatch: '+k)
        seen.add(k)
    require(seen==set(paths)-{filename},'Manifest coverage mismatch')
    return len(seen)
def normalize(k,data):
    if k=='BASELINE_SHA256.json':
        return {p:h for p,h in json.loads(data).items() if not p.startswith('recovery/')}
    if k=='sprint.py':
        return data.decode().replace('DEV-01 baseline and RC12 holds unchanged','Public DEV-01 baseline files unchanged').replace(', "rc12_recovery_files": sum(f.startswith("recovery/") for f in want)','').replace('RC12 holds unchanged.','Public source checks only.')
    return data
def verify_tree(name,root):
    rev=PINS[name]
    require(git('rev-parse',rev+'^').decode().strip()==BASELINE,'Unexpected baseline')
    paths=git('ls-tree','-r','--name-only',rev).decode().splitlines()
    selected={k for k in paths if k not in ['.gitattributes','.gitignore','README.md']}
    for k in selected:
        require(normalize(k,git('show',rev+':'+k))==normalize(k,(root/k).read_bytes()),name+' mismatch '+k)
    for sub in ['src','tests','native_tests','rc13']:
        for p in (root/sub).rglob('*'):
            if p.suffix in ['.py','.rs','.pyd'] and p.is_file():
                require(p.relative_to(root).as_posix() in selected,'Extra engine code '+p.name)
    require(not (root/'build.rs').exists(),'Unexpected Cargo build script')
    return len(selected)
def expectations(base,s):
    import re
    specs=re.findall(r'^\| (W[123]_\w+) .*?`([a-f0-9]{64})`.*?`([a-f0-9]{64})`',(repo/'WORKLOADS.md').read_text(encoding='utf8'),re.M)
    require(len(specs)==3,'Workload spec')
    maxima=list(map(int,(base/'oracle.out').read_text().split()))
    require(len(maxima)==18000,'Oracle size')
    expect={}
    for i,(name,h,status) in enumerate(specs):
        p=base/'jobs'/(name+'.jsonl')
        require(filehash(p)==h,'Workload hash '+name)
        hh=hashlib.sha256()
        with p.open('rb') as inp:
            for idx,row in enumerate(inp):
                j=json.loads(row)
                v='FOUND' if j['k']<=maxima[6000*i+idx//4] else 'EXHAUSTED'
                expect[j['id']]=v
                hh.update((j['id']+' '+v+'\n').encode())
        require(hh.hexdigest()==status,'Oracle mismatch '+name)
    return expect
def verify_rows(src,rows,expected):
    counts=Counter();nodes=0
    for i,(a,b) in enumerate(itertools.zip_longest(src,rows),1):
        require(a and b,'Input/output count')
        j=json.loads(a);r=json.loads(b)
        require(set(r)=={'id','status','witness','nodes'} and j['id']==r['id'],'Schema/order '+str(i))
        s=r['status'];w=r['witness'];m=r['nodes']
        require(type(m) is int and 0<=m<=j['budget'],'Budget '+str(i))
        require(s==expected[j['id']] or (s=='HOLD_BUDGET' and m==j['budget']),'Wrong status '+str(i))
        if s=='FOUND':
            require(type(w) is int and 0<=w<1<<j['n'] and w.bit_count()==j['k'],'Witness size')
            adj=[0]*j['n']
            for u,v in j['edges']:adj[u]|=1<<v;adj[v]|=1<<u
            for u,v in j['edges']:
                if (w>>u)&1 and (w>>v)&1:
                    common=adj[u]&adj[v]
                    require(common and not common&w,'Invalid witness '+str(i))
        else:require(w is None,'Unexpected witness')
        counts[s]+=1;nodes+=m
    return dict(counts),nodes
def reconcile(base,out,archive=None):
    roots={'ChatGPT':base/'A'/'RC13','Claude':base/'B'/'RC13_Claude'}
    for name,root in roots.items():
        out[name+'_source_files']=verify_tree(name,root)
        print('PASS source',name,out[name+'_source_files'],flush=True)
    archive=archive or base/'PRIVATE_RC13_D1_RESULTS.zip'
    out['archive_sha256']=filehash(archive)
    with zipfile.ZipFile(archive) as z:
        out['members']=manifest(z,'SHA256SUMS.txt')
        s=json.loads(z.read('summary.json'))
        require(s['status']=='PASS' and not s['failures'],'Comparison incomplete or failed')
        require(z.read('compare.py')==(base/'compare.py').read_bytes(),'Runner mismatch')
        require(z.read('WORKLOADS.md')==(repo/'WORKLOADS.md').read_bytes(),'Workload definitions differ')
        out['runner_sha256']=digest(z.read('compare.py'))
        for name,root in roots.items():
            for binary in (['rc13-kernel.exe'] if name=='ChatGPT' else ['rc13-kernel.exe','rc13-oracle.exe','rc13-batch.exe']):
                require(filehash(root/'target'/'release'/binary)==s[name+'_binaries'][binary],'Binary mismatch '+binary)
        for name in roots:
            ev=json.loads(z.read(next(k for k in z.namelist() if k.startswith(name+'_RC13_') and k.endswith('.json'))))
            require(ev['status']=='PASS' and ev['native_sha256']==s[name+'_binaries']['rc13-kernel.exe'],'Acceptance record '+name)
            if name=='ChatGPT':require(ev['batch_gate']=='PASS','Batch gate')
        require(b'BENCHMARK EXACT EQUIVALENCE PASS' in z.read('ChatGPT_profile.txt'),'Profiler')
        with zipfile.ZipFile(io.BytesIO(z.read(next(k for k in z.namelist() if k.startswith('RC13_CLAUDE_AUDIT_') and k.endswith('.zip'))))) as audit:
            manifest(audit,'SHA256SUMS')
            state=json.loads(audit.read('state.json'))
            require(state['status']=='PASS' and all(state['gates'][f'G{i:02d}']['status']=='PASS' for i in range(1,17)),'Claude sprint gates')
            for k,h in state['binaries'].items():require(s['Claude_binaries'][k+'.exe']==h,'Sprint binary drift')
        print('PASS manifests, native binary hashes and acceptance records',flush=True)
        bench=base/'jobs'/'paired.jsonl'
        expected=expectations(base,s)
        require(filehash(bench)==s['input_sha256'] and (s['jobs'],s['input_sha256']) in [(1200,'ab8c9c6bc9a3d7dace93e7695b81769fd0fad584b6b15abbcbc8fd42297dbd81'),(288000,'408ee28f221527269dac3a1951df5c69e296f2e767125098362b076002e2c68d')],'Paired workload mismatch')
        require(len(s['trials'])==15,'Trial count')
        out['jobs']=s['jobs'];out['groups']={}
        for key in ['ChatGPT_1t','Claude_1t','Claude_4t']:
            data=z.read(key+'.jsonl')
            if key=='Claude_4t':require(data==z.read('Claude_1t.jsonl'),'Parallel result drift')
            with bench.open('rb') as src:counts,nodes=verify_rows(src,io.BytesIO(data),expected)
            trials=[t for t in s['trials'] if t['group']==key]
            require(sorted(t['repeat'] for t in trials)==[1,2,3,4,5],'Repeat count')
            solved=counts.get('FOUND',0)+counts.get('EXHAUSTED',0)
            for t in trials:
                require(t['output_sha256']==digest(data) and t['counts']==counts and t['solved']==solved and t['nodes']==nodes and t['wrong']==0,'Trial mismatch '+key)
                require(t['wall_s']>0 and t['cpu_s']>=0 and t['peak_commit_mib']>0 and t['processes']>=2,'Telemetry '+key)
            med={k:statistics.median(t[k] for t in trials) for k in ['wall_s','cpu_s','peak_commit_mib','solved','nodes']}
            med['max_commit_mib']=max(t['peak_commit_mib'] for t in trials)
            require(med==s['medians'][key],'Median mismatch '+key)
            out['groups'][key]=dict(counts=counts,**med)
            print('PASS',key,counts,med,flush=True)
if __name__=='__main__':
    result={'baseline':BASELINE,'engine_commits':PINS,'harness':git('rev-parse','HEAD').decode().strip(),'status':'HOLD'}
    try:
        reconcile(Path(sys.argv[1]),result,Path(sys.argv[3]) if len(sys.argv)>3 else None)
        result['status']='PASS'
    except Exception as exc:
        result['error']=str(exc);traceback.print_exc()
    Path(sys.argv[2]).write_text(json.dumps(result,indent=2),encoding='utf8')
    print('AUDIT',result['status'])
    sys.exit(0 if result['status']=='PASS' else 1)
