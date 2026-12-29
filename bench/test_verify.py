import io, json, unittest, zipfile
from verify import verify_rows, manifest, digest

class Checks(unittest.TestCase):
    def row(self,status,w,m=2):
        job=dict(n=4,edges=[[0,1],[0,2],[1,2]],id='q',k=3,budget=3)
        r=dict(id='q',status=status,witness=w,nodes=m)
        return verify_rows([json.dumps(job)],[json.dumps(r)],{'q':'FOUND'})
    def test_witness(self):
        self.assertEqual(self.row('FOUND',11),({'FOUND':1},2))
        with self.assertRaises(ValueError):self.row('FOUND',7)
    def test_status(self):
        with self.assertRaises(ValueError):self.row('EXHAUSTED',None)
        with self.assertRaises(ValueError):self.row('HOLD_BUDGET',None)
        self.assertEqual(self.row('HOLD_BUDGET',None,3),({'HOLD_BUDGET':1},3))
    def test_manifest(self):
        for data in (b'expected',b'changed'):
            b=io.BytesIO()
            with zipfile.ZipFile(b,'w') as z:
                z.writestr('entry',data)
                z.writestr('sums',digest(b'expected')+'  entry\n')
            with zipfile.ZipFile(b) as z:
                if data==b'expected':self.assertEqual(manifest(z,'sums'),1)
                else:
                    with self.assertRaises(ValueError):manifest(z,'sums')
