"""Simulated checkpoint recovery. Real native timings require the Windows host."""
import json,sys,tempfile,unittest,zipfile
from pathlib import Path
from unittest.mock import patch
import resume as r

class Recovery(unittest.TestCase):
    def test_resume_and_reentry(self):
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp);work=base/'resume';work.mkdir()
            raw=b'{"id":"q","status":"FOUND","witness":1,"nodes":1}\n'
            h=r.digest(raw)
            bench=base/'jobs/paired.jsonl';bench.parent.mkdir()
            bench.write_bytes(b'{"id":"q","n":1,"edges":[],"budget":1,"k":1}\n')
            s=dict(status='INCOMPLETE',failures=[],jobs=288000,python=sys.version,rustc='test',cargo='test',
                   trials=[],gates={},input_sha256='408ee28f221527269dac3a1951df5c69e296f2e767125098362b076002e2c68d')
            for name,d in [('ChatGPT','A/RC13'),('Claude','B/RC13_Claude')]:
                root=base/d
                (root/'evidence').mkdir(parents=True)
                (root/'evidence/RC13_test.json').write_text(json.dumps(dict(status='PASS',batch_gate='PASS',native_sha256=h)))
                p=root/'target/release/rc13-kernel.exe';p.parent.mkdir(parents=True);p.write_bytes(raw)
                s[name+'_binaries']={p.name:h}
            (base/'compare.py').write_bytes(b'# simulated')
            audit=root/'audit';audit.mkdir();(audit/'test_PASS.zip').write_bytes(b'stub')
            stats=dict(wall_s=1,cpu_s=.5,peak_commit_mib=10,processes=2)
            for name,n,i in r.PLAN[:4]:
                s['trials'].append(dict(stats,group=name+'_1t',repeat=i,wrong=0,counts={'FOUND':1},nodes=1,solved=1,output_sha256=h))
                s['gates'][r.ident(name,n,i)]={'status':'PASS'}
            saved=base/'initial';saved.mkdir()
            for name in ['ChatGPT','Claude']:(saved/(name+'_1t.jsonl')).write_bytes(raw)
            (saved/'WORKLOADS.md').write_bytes((r.v.repo/'WORKLOADS.md').read_bytes())
            (saved/'progress.txt').write_bytes(b'')
            (saved/'compare.py').write_bytes((base/'compare.py').read_bytes())
            r.atomic(saved/'summary.json',s)
            archive=base/'PRIVATE_RC13_D1_RESULTS.zip';r.pack(saved,archive)
            args=[base,r.filehash(archive),r.filehash(base/'compare.py'),work,{}]
            calls=[]
            def measure(root,b,out,n,limit):
                calls.append((root.name,n));out.write_bytes(raw);return stats.copy()
            orig=r.filehash
            with patch.object(r,'filehash',side_effect=lambda p:s['input_sha256'] if p==bench else orig(p)),patch.object(r.v,'verify_tree',return_value=1),patch.object(r.v,'git',return_value=b'head'),patch.object(r.v,'expectations',return_value=dict.fromkeys(['q']+list(range(71999)),'FOUND')),patch.object(r.v,'reconcile'),patch.object(r.subprocess,'check_output',return_value='test'),patch.object(r.engine,'measure',side_effect=measure),patch.object(r.engine,'log'),patch.dict(r.os.environ,{}):
                r.run(*args)
                self.assertEqual(len(calls),11)
                self.assertEqual(calls.count(('RC13',1)),3)
                self.assertEqual(calls.count(('RC13_Claude',4)),5)
                self.assertEqual(args[-1]['status'],'PASS')
                r.run(*args)
                self.assertEqual(len(calls),11)
                (work/'Claude_4t_run5.json').write_text('{}')
                with self.assertRaises((KeyError,ValueError)):r.run(*args)
                self.assertEqual(len(calls),11)
    def test_invalid_digest(self):
        with self.assertRaises(ValueError):
            r.check_record(dict(group='A',repeat=1,output_sha256='bad'),'A',1,'ok',{},0)
