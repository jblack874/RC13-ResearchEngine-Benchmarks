import unittest
from rc13.reference import graph_reference,brute_force,validate
from rc13.verify import cases

class ReferenceTests(unittest.TestCase):
    def test_example(self):
        r=graph_reference(5,[(0,1),(0,2),(1,2),(3,4)])
        self.assertEqual(r["degrees"],[2,2,2,1,1])
        self.assertEqual(r["triangle_counts"],[1,1,1,0,0])
        self.assertEqual(r["triangles"],[7])
        self.assertEqual(r["maximal_23"],[7,24])
        self.assertEqual(r["support"],[[0,1,1],[0,2,1],[1,2,1],[3,4,0]])
        self.assertIsNotNone(brute_force(5,[7,24],3))
        self.assertIsNone(brute_force(5,[7,24],4))
    def test_k4(self):
        r=graph_reference(4,[(0,1),(0,2),(0,3),(1,2),(1,3),(2,3)])
        self.assertFalse(r["k4_free"])
        self.assertIsNone(r["maximal_23"])
    def test_empty(self):
        self.assertEqual(brute_force(0,[],0),0)
        self.assertIsNone(brute_force(0,[0],0))
    def test_invalid(self):
        for x in [(21,[],0,0),(3,[(0,0)],1,1),(3,[(0,1),(0,1)],1,1),(3,[(1,0)],1,1),(3,[],4,0),(3,[],1,-1)]:
            with self.subTest(x=x), self.assertRaises(ValueError): validate(*x)
    def test_fixtures(self):
        count=0
        for n,e,k,b in cases():
            r=graph_reference(n,e,k,b)
            self.assertEqual(sum(r["degrees"]),2*len(e))
            self.assertEqual(sum(r["triangle_counts"]),3*len(r["triangles"]))
            self.assertEqual(sum(s for a,b,s in r["support"]),3*len(r["triangles"]))
            count+=1
        self.assertGreater(count,400)
