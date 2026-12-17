import io
import math
import struct
import unittest
import xml.etree.ElementTree as ET
from dataclasses import replace
from unittest.mock import patch

from revit import export_revit, member_role, section_geometry
from robot import Member, parse_rtd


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
    def streams(modes=(4,), angles=(0.0,)):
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
        block(lib + "SRDIM", "33d", dims)
        return basic, files

    @staticmethod
    def parse(records):
        with patch("robot.olefile.OleFileIO") as reader:
            doc = reader.return_value.__enter__.return_value
            doc.exists.side_effect = records.__contains__
            doc.openstream.side_effect = lambda key: io.BytesIO(records[key])
            return parse_rtd(b"")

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
