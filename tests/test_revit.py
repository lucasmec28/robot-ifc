import io
import math
import struct
import unittest
import xml.etree.ElementTree as ET
from dataclasses import replace
from unittest.mock import patch

from revit import export_revit, member_role, section_geometry
from exchange import split_ifc_members
from robot import Member, parse_rtd
from rtd_profiles import SectionDrawing


ANGLE = "(S((L 0 0)(L .075 0)(L .075 .008)(L .008 .008)(L .008 .075)(L 0 .075)))"
CHANNEL = (
    "(S((L 0 0)(L .06 0)(L .06 .01)(L .005 .01)"
    "(L .005 .15)(L .06 .15)(L .06 .16)(L 0 .16)))"
)
I_SECTION = (
    "(S((L -.05 0)(L .05 0)(L .05 .01)(L .003 .01)(L .003 .19)"
    "(L .05 .19)(L .05 .2)(L -.05 .2)(L -.05 .19)(L -.003 .19)"
    "(L -.003 .01)(L -.05 .01)))"
)


def example():
    return Member(
        12, (2, 5), ((0, 0, 1), (1, -2, 1)), "A & B", "Aço", ANGLE,
        gamma=-math.pi / 2,
    )


class RevitTest(unittest.TestCase):
    def test_profiles_by_geometry_without_section_designation(self):
        for code, expected, dims in (
            (ANGLE, "L", (75, 75, 8, 8)),
            (CHANNEL, "U", (160, 60, 5, 10)),
            (I_SECTION, "W", (200, 100, 6, 10)),
        ):
            with self.subTest(expected=expected):
                shape, measured, warning = section_geometry("custom", code, ())
                self.assertEqual((shape, measured, warning), (expected, dims, ""))

    def test_disagreement_and_unsupported_sections_require_review(self):
        self.assertTrue(section_geometry("L75x75x12", ANGLE, ())[2])
        self.assertFalse(section_geometry("L 75 X 75 X 7,9", ANGLE, ())[2])
        self.assertTrue(section_geometry("U", CHANNEL, (.17, .06, .005, .01))[2])
        for invalid in ("", "(S((L 0 0)(L .1 0)(L .1 .1)(L 0 .1)))"):
            shape, dims, warning = section_geometry("W", invalid, ())
            self.assertEqual((shape, dims), ("?", (0,) * 4))
            self.assertTrue(warning)

    def test_role_decision(self):
        bar = example()
        self.assertEqual(member_role(bar), "beam")
        self.assertEqual(member_role(replace(bar, design_label="CV. H.")), "brace")
        for end, role in (((0.000001, 0, 4), "column"), ((0.75, 0, 2), "brace")):
            self.assertEqual(member_role(replace(bar, ends=((0, 0, 0), end))), role)

    def test_grouping_original_ids_units_and_xml(self):
        bar = example()
        members = [
            bar,
            replace(bar, number=44, material="Aço 2"),
            replace(bar, number=57, design_label="CV. H."),
        ]
        xml = export_revit(members, "Teste <1>", "a" * 64, " X- ")
        root = ET.fromstring(xml)
        self.assertEqual(root.attrib, {
            "title": "Teste <1>", "source": "a" * 64, "version": "1",
            "units": "mm", "prefix": "X-",
        })
        p, q = root.findall("Profiles/Profile")
        self.assertEqual((p.get("name"), p.get("count")), ("A & B", "2"))
        self.assertEqual((q.get("role"), q.get("count")), ("brace", "1"))
        a, b, c = root.findall("Bars/Bar")
        self.assertEqual([x.get("id") for x in (a, b, c)], ["12", "44", "57"])
        self.assertEqual((a.get("n1"), a.get("n2")), ("2", "5"))
        self.assertEqual([a.get(k) for k in ("x2", "y2", "z2")], ["1000", "-2000", "1000"])
        self.assertAlmostEqual(float(a.get("gamma")), bar.gamma, places=13)
        self.assertEqual(b.get("material"), "Aço 2")
        self.assertEqual((a.get("profile"), b.get("profile")), (p.get("id"),) * 2)
        self.assertEqual(c.get("profile"), q.get("id"))

    def test_no_duplicate_zero_length_or_nonfinite_bars(self):
        bar = example()
        for bars in ([], [bar, bar], [replace(bar, gamma=math.inf)],
                     [replace(bar, ends=(bar.ends[0],) * 2)]):
            with self.assertRaises(ValueError):
                export_revit(bars, "Teste", "a" * 64)


class ReaderTest(unittest.TestCase):
    """Synthetic RV6 records. These test optional streams, not specific releases."""

    @staticmethod
    def streams(modes=(4,), angles=(0.0,), drawing=False):
        files = {}

        def block(name, fmt, *rows):
            row = struct.Struct("<" + fmt)
            files[name] = struct.pack("<HHII", 50, row.size, 32, len(rows)) + bytes(20)
            files[name] += b"".join(row.pack(*values) for values in rows)

        def texts(name, *labels):
            data, offsets = b"", []
            for value in labels:
                raw = value.encode("utf-16le")
                offsets.append((48, len(data) + 1, len(raw), 0))
                data += raw
            block(name + "ATR", "4i", *offsets)
            block(name + "NAM", "B", *((x,) for x in data))

        r, lib = "RV6STR/", "RV6STR.003/"
        texts(lib + "Lnm", "ANGLE A", "Steel", "CV. H.")
        texts(lib + "SO", ANGLE)
        block(lib + "LBREC", "i", (1,), (1,), (1,))
        block(lib + "SBREC", "4i", (1, 0, 1, 1))
        block(r + "SBREC.LBL", "i", (1,))
        block(r + "MAREC.LBL", "i", (2,))
        block(r + "SBREC", "4i", (1, 0, 1, 1))
        block(r + "NDNUM", "i", (31,), (80,), (81,))
        block(r + "NDCOR", "3d", (0, 0, 0), (2, 0, 0), (2, 2, 0))
        indices = range(1, len(modes) + 1)
        block(r + "ELDAT", "2i", *((i, i + 1) for i in indices))
        block(r + "ELA01", "i", *((1,) for _ in indices))
        if angles is not None:
            block(r + "ELANG", "d", *((angle,) for angle in angles))
        masks = {2: [], 4: []}
        selections = []
        for i, mode in enumerate(modes):
            masks[mode].append((~(1 << i),))
            selections.append((mode, len(masks[mode]), 1, i + 1))
        if masks[2]:
            block(r + "OFDAT/OEREC", "i", *masks[2])
        if masks[4]:
            block(r + "OFDAT/OETYP", "i", *((1,) for _ in masks[4]))
            block(r + "OFDAT/OEDAT", "i", *masks[4])
        block(r + "OFDAT/OEATR", "4i", *selections)
        block(r + "OFDAT/OBNUM", "i", *((24 + i,) for i in indices))
        block(r + "OFDAT/OBNUM.RUI", "i", *((14 + i,) for i in indices))
        block(r + "OFDAT/OBTYP", "h", *((7,) for _ in indices))
        block(r + "OFDAT/OBA06", "i", *((i,) for i in indices))
        basic = files.copy()
        block(r + "RdmDtREC.LBL", "i", (3,))
        block(r + "RdmObATR", "4i", (2, 1, 1, 1))
        block(r + "RdmObREC", "i", (-2,))
        dims = [0.] * 33
        dims[14:18] = [.075, .075, .008, .008]
        if drawing:
            # SO ends at row 1. SH row 2 points back at drawing 1, whose
            # coordinates start at row 2 of SHRC2. The offsets are independent.
            block(lib + "SBREC", "4i", (2, 0, 1, 1))
            block(lib + "SHRC1", "iHH", (0, 0, 0), (1, 1, 0))
            block(lib + "SHDIM", "2id", (2, 10, .1))
            points = [(30, 30), (105, 30), (105, 38), (105, 38), (38, 38),
                      (38, 38), (38, 105), (38, 105), (30, 105), (30, 30)]
            block(lib + "SHRC2", "2d2i", (0., 0., 0, 0),
                  *((x, y, ord("T" if i else "D"), 0) for i, (x, y) in enumerate(points)))
            block(lib + "SBFLG", "3H", (0, 0, 0), (0, 0, 1))
            block(lib + "SBANG", "d", (0,), (math.pi / 4,))
            dims[1] = .001136
            dims[7:11] = [.055, .020, .055, .020]
        block(lib + "SRDIM", "33d", dims)
        return basic, files

    @staticmethod
    def parse(records, **kwargs):
        with patch("robot.olefile.OleFileIO") as reader:
            doc = reader.return_value.__enter__.return_value
            doc.exists.side_effect = records.__contains__
            doc.openstream.side_effect = lambda key: io.BytesIO(records[key])
            return parse_rtd(b"", **kwargs)

    @staticmethod
    def rewrite(records, key, fmt, *rows):
        layout = struct.Struct("<" + fmt)
        header = struct.pack("<HHII", 50, layout.size, 32, len(rows)) + bytes(20)
        records["RV6STR/" + key] = header + b"".join(layout.pack(*row) for row in rows)

    def test_object_without_element_does_not_shift_following_bar(self):
        records, _ = self.streams((2, 4), (0.1, 0.8))
        self.rewrite(records, "OFDAT/OBA06", "i", (0,), (2,))
        self.rewrite(records, "OFDAT/OEATR", "4i", (0, 0, 0, 0), (4, 1, 1, 2))
        excluded = {}
        (bar,), notes = self.parse(records, excluded=excluded)
        self.assertEqual((bar.number, bar.nodes, bar.gamma), (26, (80, 81), 0.8))
        self.assertEqual(list(excluded), [25])
        self.assertIn("OBA06 = 0", excluded[25])
        self.assertIn("parcial", notes[0])
        self.assertIn("25", notes[0])

    def test_invalid_geometry_references_never_reuse_another_record(self):
        for key, fmt, rows, reason in (
            ("OFDAT/OBA06", "i", [(1,), (3,)], "ELDAT"),
            ("ELDAT", "2i", [(1, 2), (2, 0)], "NDCOR"),
            ("ELA01", "i", [(1,), (0,)], "SBREC.LBL"),
            ("OFDAT/OEREC", "i", [(-2,), (-7,)], "ELA01"),
            ("OFDAT/OEATR", "4i", [(2, 1, 1, 1)], "OEATR"),
        ):
            with self.subTest(key=key):
                records, _ = self.streams((2, 2), (0.3,))
                self.rewrite(records, key, fmt, *rows)
                (bar,), notes = self.parse(records)
                self.assertEqual((bar.number, bar.nodes), (25, (31, 80)))
                self.assertEqual(len(notes), 1)
                self.assertIn("26", notes[0])
                self.assertIn(reason, notes[0])

    def test_no_valid_bar_reports_the_actual_reference(self):
        records, _ = self.streams()
        self.rewrite(records, "OFDAT/OBA06", "i", (9,))
        with self.assertRaisesRegex(ValueError, r"Barra 25.*ELDAT.*9"):
            self.parse(records)

    def test_missing_metadata_keeps_axis_and_reports_only_bad_fields(self):
        records, _ = self.streams()
        self.rewrite(records, "MAREC.LBL", "i", (9,))
        for name in ("SUREC", "RLREC"):
            self.rewrite(records, name, "2i", (1, 0))
            self.rewrite(records, name + ".RUI", "i", (1,))
            self.rewrite(records, name + ".LBL", "i", (9,))
        (bar,), notes = self.parse(records)
        self.assertEqual((bar.material, bar.supports, bar.release), ("", ("", ""), ""))
        self.assertEqual((bar.section, bar.nodes), ("ANGLE A", (31, 80)))
        for field in ("material", "apoio", "liberação"):
            self.assertTrue(any(field in note and "25" in note for note in notes))

    def test_missing_contour_preserves_axis_and_never_uses_a_neighbour(self):
        records, _ = self.streams()
        lib = "RV6STR.003/"
        for shape_id in (0, 2):
            with self.subTest(shape_id=shape_id):
                records[lib + "SBREC"] = records[lib + "SBREC"][:32] + struct.pack(
                    "<4i", shape_id, 0, 1, 1
                )
                (bar,), _ = self.parse(records)
                self.assertEqual(bar.nodes, (31, 80))
                self.assertEqual((bar.outline, bar.ifc_profile), ("", ()))

    def test_no_contour_table_uses_verified_dimensions_only(self):
        records, _ = self.streams()
        lib = "RV6STR.003/"
        del records[lib + "SONAM"], records[lib + "SOATR"]
        dims = [0.] * 33
        dims[1], dims[7:11], dims[14:16] = 0.02, [.05, .05, .1, .1], [.2, .1]
        mec = [0.] * 16
        mec[0], mec[6:12] = 0.02, [.1, .2, .05, .1, .05, .1]
        for name, fmt, data in (
            ("SRDIM", "33d", dims), ("SBMEC", "16d", mec), ("SBFLG", "3h", [0, 5, 92]),
        ):
            row = struct.pack("<" + fmt, *data)
            records[lib + name] = struct.pack("<HHII", 50, len(row), 12, 1) + row
        (bar,), notes = self.parse(records)
        self.assertEqual(bar.ifc_profile, ("IfcRectangleProfileDef", (0.1, 0.2)))
        self.assertIn("reconstruídos", notes[0])

    def test_dense_only_and_mixed_selections_with_short_angles(self):
        for modes in ((2, 2), (2, 4), (4, 2)):
            with self.subTest(modes=modes):
                records, _ = self.streams(modes, (math.pi / 2,))
                members, warnings = self.parse(records)
                self.assertEqual([m.number for m in members], [25, 26])
                self.assertEqual([m.gamma for m in members], [math.pi / 2, 0.0])
                self.assertEqual([m.nodes for m in members], [(31, 80), (80, 81)])
                self.assertEqual(len(warnings), 1)
                self.assertIn("barra 26", warnings[0])

    def test_short_empty_or_absent_text_table_uses_linked_drawing(self):
        lib = "RV6STR.003/"
        for variant in ("short", "absent", "empty"):
            with self.subTest(variant=variant):
                _, records = self.streams((2, 4), (.2, .3), drawing=True)
                if variant == "absent":
                    del records[lib + "SOATR"], records[lib + "SONAM"]
                elif variant == "empty":
                    rows = bytearray(records[lib + "SOATR"])
                    struct.pack_into("<I", rows, 8, 2)
                    records[lib + "SOATR"] = rows + bytes(16)
                (a, b), warnings = self.parse(records)
                self.assertIsInstance(a.outline, SectionDrawing)
                self.assertIs(a.outline, b.outline)
                self.assertAlmostEqual(a.gamma, .2 + math.pi / 4)
                self.assertAlmostEqual(b.gamma, .3 + math.pi / 4)
                self.assertAlmostEqual(a.outline.area, .001136)
                self.assertEqual(section_geometry(a.section, a.outline, a.section_dims)[0], "L")
                self.assertEqual(len(warnings), 1)
                self.assertIn("2 barras", warnings[0])

    def test_bad_drawing_does_not_reuse_another_profile(self):
        for table, offset, fmt, value in (
            ("SHRC1", 8, "i", 0), ("SHDIM", 0, "i", 3),
            ("SHDIM", 8, "d", .2), ("SHRC2", 24, "d", math.nan),
            ("SHRC2", 24 * 10, "d", 31.), ("SBFLG", 10, "H", 31),
            ("SBANG", 8, "d", math.inf),
            ("SRDIM", 64, "d", .01),
        ):
            with self.subTest(table=table, offset=offset):
                _, records = self.streams(drawing=True)
                key = "RV6STR.003/" + table
                data = bytearray(records[key])
                struct.pack_into("<" + fmt, data, 32 + offset, value)
                records[key] = data
                (bar,), _ = self.parse(records)
                self.assertEqual(bar.nodes, (31, 80))
                supported, excluded = split_ifc_members([bar])
                self.assertFalse(supported)
                self.assertIn("ANGLE A", excluded[25])

    def test_missing_angles_warn_but_invalid_angles_still_fail(self):
        records, _ = self.streams((2,), None)
        (bar,), warnings = self.parse(records)
        self.assertEqual(bar.gamma, 0.0)
        self.assertIn("barra 25", warnings[0])
        records, _ = self.streams((2,), (math.nan,))
        with self.assertRaisesRegex(ValueError, "Geometria inválida"):
            self.parse(records)

    def test_missing_required_selection_records_still_fail(self):
        for mode, name in ((2, "OEREC"), (4, "OETYP"), (4, "OEDAT")):
            with self.subTest(name=name):
                records, _ = self.streams((mode,))
                del records["RV6STR/OFDAT/" + name]
                with self.assertRaisesRegex(ValueError, name):
                    self.parse(records)

    def test_layouts_with_and_without_optional_records(self):
        basic, enriched = self.streams()
        incompatible = dict(enriched)
        incompatible["RV6STR.003/SRDIM"] = bytes(4)
        incompatible["RV6STR.003/SBMEC"] = bytes(4)
        incompatible["RV6STR.003/SBFLG"] = bytes(4)
        incompatible["RV6STR/RdmObATR"] = bytes(4)
        for records, role in ((basic, "beam"), (enriched, "brace"), (incompatible, "beam")):
            with self.subTest(role=role):
                (m,), warnings = self.parse(records)
                self.assertEqual(warnings, [])
                self.assertEqual(m.number, 25)
                self.assertEqual(member_role(m), role)
                self.assertEqual(bool(m.section_dims), role == "brace")
                self.assertEqual(m.nodes, (31, 80))
                root = ET.fromstring(export_revit([m], "Teste", "b" * 64))
                self.assertEqual(root.find("Profiles/Profile").get("shape"), "L")
