import unittest,io,zipfile,json
from frame import portal
from main import Project,design
from infinity import package,audit
class EngineTests(unittest.TestCase):
    def test_equilibrium(self):
        a=portal(4,3,25,.09,.000675,40,5)
        self.assertAlmostEqual(sum(v[0] for v in a["reactions_kN_kNm"]),-5,places=6)
        self.assertAlmostEqual(sum(v[1] for v in a["reactions_kN_kNm"]),40,places=6)
        self.assertLess(a["free_residual_N"],1e-5)
    def test_project(self):
        s=design(Project(width=40,depth=60,facing="North",floors=2,vastu=.8))["schemes"][0]
        self.assertTrue(audit(s)["geometry_pass"])
        with zipfile.ZipFile(io.BytesIO(package(s,150,1,2))) as z:
            self.assertIn("concept.dxf",z.namelist())
            self.assertEqual(json.loads(z.read("project.json"))["scheme"]["id"],s["id"])
    def test_architecture(self):
        from architecture import generate
        s=design(Project(width=40,depth=60,facing="North",floors=2,vastu=.8))["schemes"][0]
        a=generate(s)
        self.assertEqual(a["units"],"m")
        self.assertEqual(len({e["id"] for e in a["elements"]}),len(a["elements"]))
        self.assertTrue(all(min(e["size"])>0 for e in a["elements"]))
        self.assertTrue({"wall","window","slab","ceiling"} <= {e["kind"] for e in a["elements"]})
if __name__=="__main__":unittest.main()

