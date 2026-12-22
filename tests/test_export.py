import math
import unittest
from dataclasses import replace

import ifcopenshell.geom
from ifcopenshell.util import shape

from exchange import export_ifc, split_ifc_members
from robot import Member
from rtd_profiles import drawing_profile
from scene import extract, material_profile, read_ifc


class ExportTest(unittest.TestCase):
    def test_double_angle_keeps_two_solids_on_one_axis(self):
        points = [(5, 20), (45, 20), (45, 17), (43, 15), (14, 15),
                  (10, 11), (10, -18), (8, -20), (5, -20), (5, 20)]
        rows = [(50 + sign * x, 50 + y, ord("T" if i else "D"))
                for sign in (-1, 1) for i, (x, y) in enumerate(points)]
        dims = [0.] * 33
        dims[7:11] = [.045, .045, .020, .020]
        dims[14:20] = [.04, .09, .005, .005, .004, .002]
        drawing = drawing_profile(rows, .1, 6, dims)
        expected = 2 * (.005 * .075 + (1 - math.pi / 4) * (.004**2 - 2 * .002**2))
        self.assertAlmostEqual(drawing.area, expected)
        member = Member(7, (1, 2), ((0, 0, 0), (1, 0, 0)), "2L", "Steel", drawing)
        for schema in ("IFC4", "IFC2X3"):
            with self.subTest(schema=schema):
                f = export_ifc([member], "Teste", "teste", schema)
                model = read_ifc(f.to_string().encode())
                (bar,) = model.by_type("IfcMember")
                (profile,) = model.by_type("IfcCompositeProfileDef")
                self.assertEqual(len(profile.Profiles), 2)
                geometry = ifcopenshell.geom.create_shape(ifcopenshell.geom.settings(), bar)
                self.assertAlmostEqual(shape.get_volume(geometry.geometry), expected, delta=1e-6)
                self.assertEqual(material_profile(bar), ("2L", "Steel"))
        with self.assertRaisesRegex(ValueError, "separação"):
            drawing_profile(rows[:10] * 2, .1, 6, dims)

    def test_hollow_section_does_not_turn_into_a_solid_rod(self):
        def ring(r):
            return f"(A 0 0 {r} 0 -3.141593)(A 0 0 {r} 3.141593 -3.141593)(L {r} 0)"

        outline = f"(S({ring(0.0515)}) 0 ((H({ring(0.0386)}))))"
        member = Member(7, (5, 6), ((0, 0, 0), (0, 0, 2)), "Tubo", "", outline)
        for schema in ("IFC4", "IFC2X3"):
            with self.subTest(schema=schema):
                model = export_ifc([member], "Teste", "tubo", schema)
                model = read_ifc(model.to_string().encode())
                (profile,) = model.by_type("IfcArbitraryProfileDefWithVoids")
                self.assertAlmostEqual(profile.OuterCurve.Radius, 0.0515)
                self.assertAlmostEqual(profile.InnerCurves[0].Radius, 0.0386)
                settings = ifcopenshell.geom.settings()
                settings.set("mesher-linear-deflection", 1e-5)
                geometry = ifcopenshell.geom.create_shape(settings, model.by_type("IfcMember")[0])
                volume = 2 * math.pi * (0.0515**2 - 0.0386**2)
                self.assertAlmostEqual(shape.get_volume(geometry.geometry), volume, delta=volume * 0.001)

    def test_only_confirmed_profiles_are_exported(self):
        member = Member(1, (5, 6), ((0, 0, 0), (0, 0, 2)), "Retângulo", "", "",
                        ifc_profile=("IfcRectangleProfileDef", (0.1, 0.2)))
        missing = replace(member, number=2, section="Ausente", ifc_profile=())
        broken = replace(missing, number=3, outline="(S((L 0 0)(L 1 0)(L 1 1)) 0 ((H(?))))")
        flat = replace(missing, number=4, outline="(S((L 0 0)(L 1 0)(L 2 0)))")
        arc = replace(missing, number=5, outline="(S((L 0 0)(A 1 1 0.1 0 0)(L 1 0)))")
        valid, excluded = split_ifc_members([missing, member, broken, flat, arc])
        self.assertEqual(valid, [member])
        self.assertEqual(list(excluded), [2, 3, 4, 5])
        for schema in ("IFC4", "IFC2X3"):
            with self.subTest(schema=schema):
                model = export_ifc(valid, "Teste", "ret", schema)
                model = read_ifc(model.to_string().encode())
                (bar,) = model.by_type("IfcMember")
                self.assertEqual(bar.Tag, "1")
                solid = ifcopenshell.geom.create_shape(ifcopenshell.geom.settings(), bar)
                self.assertAlmostEqual(shape.get_volume(solid.geometry), 0.04)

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
