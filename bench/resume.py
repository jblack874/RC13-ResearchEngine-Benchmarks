"""Resume the full D1 Windows comparison. Never replace the original result ZIP."""
import json, os, sys, time, zipfile, shutil, traceback, statistics, subprocess, io
from pathlib import Path
import compare as engine
import verify as v
from verify import require, filehash, digest

PLAN=[(a,1,r) for r in range(1,6) for a in (['ChatGPT','Claude'] if r%2 else ['Claude','ChatGPT'])]
PLAN += [('Claude',4,r) for r in range(1,6)]
def ident(a,n,r):return f'{a}_{n}t_run{r}'
def atomic(path,obj):
    tmp=path.with_suffix('.partial')
    tmp.write_text(json.dumps(obj,indent=2),encoding='utf8')
    os.replace(tmp,path)
def check_record(t,key,r,h,counts,nodes):
    require((t['group'],t['repeat'])==(key,r),'Unexpected trial ID')
    require(t['output_sha256']==h and t['wrong']==0 and t['counts']==counts and t['nodes']==nodes,'Trial output mismatch')
    require(t['solved']==counts.get('FOUND',0)+counts.get('EXHAUSTED',0),'Solved count mismatch')
    require(t['wall_s']>0 and t['cpu_s']>=0 and t['peak_commit_mib']>0 and t['processes']>=2,'Invalid telemetry')
def pack(directory,dest):
    files=sorted(p for p in directory.iterdir() if p.is_file() and p.name!='SHA256SUMS.txt' and p.suffix!='.partial')
    tmp=dest.with_suffix('.partial')
    with zipfile.ZipFile(tmp,'w',zipfile.ZIP_DEFLATED) as z:
        for p in files:z.write(p,p.name)
        z.writestr('SHA256SUMS.txt',''.join(filehash(p)+'  '+p.name+'\n' for p in files))
    with zipfile.ZipFile(tmp) as z:v.manifest(z,'SHA256SUMS.txt')
    os.replace(tmp,dest)
def medians(rows):
    groups={}
    for key in ('ChatGPT_1t','Claude_1t','Claude_4t'):
        g=[t for t in rows if t['group']==key]
        require(sorted(t['repeat'] for t in g)==[1,2,3,4,5],'Missing or duplicate repeats')
        groups[key]={k:statistics.median(t[k] for t in g) for k in ('wall_s','cpu_s','peak_commit_mib','solved','nodes')}
        groups[key]['max_commit_mib']=max(t['peak_commit_mib'] for t in g)
    return groups
def run(base,expected_archive,expected_runner,work,out):
    archive=base/'PRIVATE_RC13_D1_RESULTS.zip'
    require(filehash(archive)==expected_archive.lower(),'Original archive hash mismatch')
    require(filehash(base/'compare.py')==expected_runner.lower(),'Original runner hash mismatch')
    evidence=work/'records';evidence.mkdir(exist_ok=True)
    roots={'ChatGPT':base/'A'/'RC13','Claude':base/'B'/'RC13_Claude'}
    engine.roots=roots;engine.e=evidence
    log=engine.log
    log('Checking original ZIP, source pins, binaries and inputs')
    with zipfile.ZipFile(archive) as z:
        v.manifest(z,'SHA256SUMS.txt')
        s=json.loads(z.read('summary.json'))
        require(not s['failures'] and s['status']=='INCOMPLETE' and s['jobs']==288000,'Expected interrupted full comparison without failed gates')
        require(z.read('compare.py')==(base/'compare.py').read_bytes(),'Runner changed')
        require(z.read('WORKLOADS.md')==(v.repo/'WORKLOADS.md').read_bytes(),'Workloads changed')
        for k in z.namelist():
            require(Path(k).name==k and ':' not in k,'Unexpected archive path')
            if k not in ['summary.json','SHA256SUMS.txt','progress.txt']:(evidence/k).write_bytes(z.read(k))
        (evidence/'initial_progress.txt').write_bytes(z.read('progress.txt'))
    require(s['python']==sys.version,'Use the original Python installation')
    for k in ('PYTHONPATH','PYTHONHOME','CARGO_TARGET_DIR','CARGO_BUILD_TARGET','PYTHONSAFEPATH'):os.environ.pop(k,None)
    os.environ.update(PYTHONUTF8='1',PYTHONNOUSERSITE='1')
    for args in (['rustc','-vV'],['cargo','--version']):
        require(subprocess.check_output(args,text=True)==s[args[0]],'Compiler version changed')
    for name,root in roots.items():
        log(f"PIN {name}: {v.verify_tree(name,root)} files matched")
        for binary,h in s[name+'_binaries'].items():
            require(filehash(root/'target'/'release'/binary)==h,'Binary changed '+binary)
        matches=[]
        for p in (root/'evidence').glob('RC13_*.json'):
            record=json.loads(p.read_text(encoding='utf8'))
            if record.get('status')=='PASS' and record.get('native_sha256')==s[name+'_binaries']['rc13-kernel.exe'] and (name=='Claude' or record.get('batch_gate')=='PASS'):matches.append(p)
        require(matches,'No matching native acceptance evidence for '+name)
        p=max(matches,key=lambda p:p.stat().st_mtime)
        shutil.copy2(p,evidence/(name+'_'+p.name))
    bench=base/'jobs'/'paired.jsonl'
    require(filehash(bench)==s['input_sha256']=='408ee28f221527269dac3a1951df5c69e296f2e767125098362b076002e2c68d','Input identity')
    expected=v.expectations(base,s)
    require(len(expected)==72000,'Oracle coverage')
    initial=s['trials'][:]
    require(0<len(initial)<15,'Expected partial trials')
    s.update(resumed_from=expected_archive,verification_head=v.git('rev-parse','HEAD').decode().strip(),original_trials=len(initial))
    seen={}
    for i,(name,n,r) in enumerate(PLAN):
        key=f'{name}_{n}t';label=ident(name,n,r)
        saved=work/(label+'.json')
        kept=evidence/(key+'.jsonl')
        existing=i<len(initial) or saved.exists()
        if existing:
            if i<len(initial):
                t=initial[i]
                require(s['gates'][label]['status']=='PASS','Original gate missing')
            else:
                t=json.loads(saved.read_text(encoding='utf8'))
            if key not in seen:
                log('Rechecking saved witnesses and statuses for '+key)
                with bench.open('rb') as f,kept.open('rb') as o:counts,nodes=v.verify_rows(f,o,expected)
                seen[key]=(filehash(kept),counts,nodes)
            check_record(t,key,r,*seen[key])
            log(f'[SKIP verified {i+1}/15] {label} {t["wall_s"]:.4f}s')
        else:
            require(filehash(bench)==s['input_sha256'],'Workload changed')
            log(f'[RUN {i+1}/15] {label}')
            output=roots[name]/'result.jsonl'
            output.unlink(missing_ok=True)
            t=engine.measure(roots[name],bench,output,n,3600)
            h=filehash(output)
            reference='Claude_1t' if n==4 else key
            require(reference in seen and h==seen[reference][0],'Output differs from validated serial results')
            if key not in seen:
                shutil.copyfile(output,kept)
                seen[key]=seen[reference]
            _,counts,nodes=seen[key]
            t.update(group=key,repeat=r,output_sha256=h,counts=counts,nodes=nodes,wrong=0,examples=[],solved=counts.get('FOUND',0)+counts.get('EXHAUSTED',0))
            check_record(t,key,r,*seen[key])
            atomic(saved,t)
            log(f'[PASS] {label} wall={t["wall_s"]:.4f}s peak={t["peak_commit_mib"]:.2f} MiB')
        if i>=len(initial):
            s['trials'].append(t)
            s['gates'][label]={'status':'PASS','wall_s':t['wall_s']}
        atomic(evidence/'summary.json',s)
    s['medians']=medians(s['trials'])
    log(json.dumps(s['medians'],indent=2))
    root=roots['Claude']
    def audits():return sorted((root/'audit').glob('*_PASS.zip'))
    if not audits():
        states=sorted((root/'runs').glob('*/state.json'))
        args=['sprint.py']
        if states:
            previous=json.loads(states[-1].read_text(encoding='utf8'))
            require('status' not in previous,'Previous sprint ended without a PASS archive. Inspect state.')
            args+=['--resume']
        log('Running Claude supplemental sprint with its own regression, calibration and soak gates')
        engine.command('Claude','Claude_sprint',*args)
    require(len(audits())==1,'Expected a single passing sprint archive')
    audit=audits()[0]
    shutil.copy2(audit,evidence/audit.name)
    s['gates']['Claude_sprint']={'status':'PASS'}
    s['status']='PASS'
    atomic(evidence/'summary.json',s)
    shutil.copy2(Path(__file__),evidence/'resume.py')
    payload=work/'resumed.zip'
    pack(evidence,payload)
    log('Verifying all 15 records, 3 output sets and nested sprint manifest')
    v.reconcile(base,out,payload)
    out['status']='PASS'
def main():
    base=Path(sys.argv[1]).resolve()
    work=base/'D1_resume';work.mkdir(exist_ok=True)
    out={'status':'HOLD','pins':v.PINS,'head':v.git('rev-parse','HEAD').decode().strip()}
    try:
        run(base,sys.argv[2],sys.argv[3],work,out)
    except BaseException as ex:
        out['error']=repr(ex);out['traceback']=traceback.format_exc()
        print(out['traceback'])
    finally:
        atomic(work/'verification.json',out)
        dest=work/('PRIVATE_D1_'+out['status']+'.zip')
        tmp=work/'final.partial'
        with zipfile.ZipFile(tmp,'w',zipfile.ZIP_DEFLATED) as z:
            z.write(work/'verification.json','verification.json')
            if out['status']=='PASS':z.write(work/'resumed.zip','resumed.zip')
            else:
                for p in (work/'records').glob('*.txt'):z.write(p,'diagnostics/'+p.name)
                for p in work.glob('*_run*.json'):z.write(p,'checkpoints/'+p.name)
                if (work/'records/summary.json').exists():z.write(work/'records/summary.json','summary.json')
        with zipfile.ZipFile(tmp) as z:require(z.testzip() is None,'Final archive damaged')
        os.replace(tmp,dest)
        print('FINAL',out['status'],dest,filehash(dest))
    return 0 if out['status']=='PASS' else 1
if __name__=='__main__':sys.exit(main())
