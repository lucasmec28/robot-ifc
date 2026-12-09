import unittest

import ifcopenshell.geom
from ifcopenshell.util import shape

from exchange import export_ifc
from robot import Member
from scene import extract, material_profile, read_ifc


class ExportTest(unittest.TestCase):
    def test_equivalent_members_in_both_schemas(self):
        # The upper-right corner of the section is a clockwise quarter-circle.
        member = Member(
            9,
            (10, 12),
            ((0.0, 1.0, 0.0), (2.0, 1.0, 3.0)),
            "Perfil com raio",
            "Aço",
            "(S((L 0 0)(L 0 0.1)(L 0.08 0.1)"
            "(A 0.08 0.08 0.02 1.5707963267948966 -1.5707963267948966)(L 0.1 0)) 0 ())",
            gamma=0.2,
            supports=("Engastado", ""),
            release="Rótula final",
            freedoms=("", "RY, RZ"),
        )
        guids, volumes = [], []
        for schema in ("IFC4", "IFC2X3"):
            with self.subTest(schema=schema):
                export = export_ifc([member], "Pórtico", "teste", schema)
                model = read_ifc(export.to_string().encode())
                self.assertEqual(model.schema, schema)
                (bar,) = model.by_type("IfcMember")
                guids.append(bar.GlobalId)
                self.assertEqual(
                    material_profile(bar), (member.section, member.material)
                )
                geometry = ifcopenshell.geom.create_shape(
                    ifcopenshell.geom.settings(), bar
                )
                volumes.append(shape.get_volume(geometry.geometry))
                self.assertGreater(volumes[-1], 0)
                (row,) = extract(model, "Pórtico")["members"]
                self.assertEqual(row["nodes"], [10, 12])
                self.assertEqual(row["supp"], list(member.supports))
                self.assertEqual(row["free"], list(member.freedoms))
                self.assertEqual(row["release"], member.release)
                if schema == "IFC2X3":
                    self.assertTrue(
                        all(obj.OwnerHistory for obj in model.by_type("IfcRoot"))
                    )
                    self.assertEqual(len(model.by_type("IfcTrimmedCurve")), 1)
        self.assertEqual(guids[0], guids[1])
        self.assertAlmostEqual(volumes[0], volumes[1], places=8)
