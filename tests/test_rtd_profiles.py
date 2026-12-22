import math
import unittest

from rtd_profiles import drawing_profile, parametric_profile


def records(width, depth, area, parameters):
    x, y = width / 2, depth / 2
    mechanics, dimensions = [0.0] * 16, [0.0] * 33
    mechanics[0] = dimensions[1] = area
    mechanics[6:12] = width, depth, x, y, x, y
    dimensions[7:11] = x, x, y, y
    dimensions[14:18] = parameters
    return mechanics, dimensions


class SectionDrawingTest(unittest.TestCase):
    def test_parallel_flange_i_preserves_four_root_radii(self):
        xy = [(-30, -50), (30, -50), (30, -44), (6, -44), (2, -40),
              (2, 40), (6, 44), (30, 44), (30, 50), (-30, 50), (-30, 44),
              (-6, 44), (-2, 40), (-2, -40), (-6, -44), (-30, -44), (-30, -50)]
        rows = [(50 + x, 50 + y, ord("T" if i else "D")) for i, (x, y) in enumerate(xy)]
        _, dims = records(.06, .10, .0011, (.10, .06, .004, .006))
        dims[18] = .004
        profile = drawing_profile(rows, .10, 20, dims)
        arcs = [values for op, values in profile.loops[0] if op == "A"]
        self.assertEqual(len(arcs), 4)
        self.assertTrue(all(arc[-1] == -math.pi / 2 for arc in arcs))
        self.assertAlmostEqual(profile.area, .001072 + (4 - math.pi) * .004**2)
        dims[18] = .003
        with self.assertRaisesRegex(ValueError, "tangentes"):
            drawing_profile(rows, .10, 20, dims)

    def test_channel_keeps_sloped_flange_and_offset(self):
        xy = [(-10, -50), (30, -50), (30, -46), (30, -46), (-6, -44), (-6, -44),
              (-6, 44), (-6, 44), (30, 46), (30, 46), (30, 50), (-10, 50), (-10, -50)]
        rows = [(50 + x, 50 + y, ord("T" if i else "D")) for i, (x, y) in enumerate(xy)]
        _, dims = records(.04, .10, .00076, (.10, .04, .004, .005))
        dims[7:9] = .03, .01
        profile = drawing_profile(rows, .1, 38, dims)
        self.assertEqual(len(profile.loops[0]), 8)
        self.assertAlmostEqual(profile.area, .00076)


class ParametricProfileTest(unittest.TestCase):
    def test_verified_profiles(self):
        examples = (
            ((0, 2, 94), records(.5, .5, .030625, (.45, .5, .0125, .025)),
             ("IfcIShapeProfileDef", (.5, .5, .0125, .025))),
            ((0, 5, 92), records(.116, .01, .00116, (.01, .116, 0, 0)),
             ("IfcRectangleProfileDef", (.116, .01))),
            ((0, 1, 91), records(.04, .044, .00032, (.044, .04, .002, .002)),
             ("IfcRectangleHollowProfileDef", (.04, .044, .002))),
            ((0, 4, 101), records(.0086, .0086, .000058088048164875276, (0, 0, .0043, 0)),
             ("IfcCircleProfileDef", (.0043,))),
            ((0, 0, 44), records(.1, .1, math.pi * .0025, (.1, .1, 0, 0)),
             ("IfcCircleProfileDef", (.05,))),
            ((0, 0, 36), records(.1143, .1143, .001032256, (.1143, .1143, .0029464, .0029464)),
             ("IfcCircleHollowProfileDef", (.05715, .0029464))),
        )
        for flags, data, expected in examples:
            with self.subTest(flags=flags):
                self.assertEqual(parametric_profile(flags, *data), expected)

    def test_inconsistent_or_incomplete_records(self):
        flags = (0, 1, 91)
        m, d = records(.04, .044, .00032, (.044, .04, .002, .002))
        self.assertIsNone(parametric_profile((0, 1, 92), m, d))
        self.assertIsNone(parametric_profile(flags, m[:4], d))
        self.assertIsNone(parametric_profile(flags, m, d[:10]))
        for slot, index, value in (
            (0, 0, .00030), (1, 1, .00030), (0, 7, .04), (0, 8, .019),
            (1, 9, .021), (1, 16, .001), (1, 14, math.inf), (0, 6, math.nan),
        ):
            with self.subTest(slot=slot, index=index):
                data = [m.copy(), d.copy()]
                data[slot][index] = value
                self.assertIsNone(parametric_profile(flags, *data))

    def test_incorrect_area_even_when_both_tables_agree(self):
        data = records(.04, .044, .00035, (.044, .04, .002, .002))
        self.assertIsNone(parametric_profile((0, 1, 91), *data))
