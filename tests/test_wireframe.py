import io
import unittest

import ezdxf
import ifcopenshell.geom
import numpy as np
from ifcopenshell.util import shape, unit

from demo import example
from robot import Member
from wireframe import Axis, from_ifc, from_robot, write_dxf


class WireframeTest(unittest.TestCase):
    def test_rtd_preserves_endpoints_and_ids_without_extra_entities(self):
        members = [
            Member(14, (8, 42), ((1.0, 2.0, 3.0), (4.0, 6.0, 8.0)), "W/1", "Aço", ""),
            Member(27, (42, 19), ((4.0, 6.0, 8.0), (4.0, 6.0, 10.0)), "W:1", "Aço", ""),
        ]
        content = write_dxf(from_robot(members).axes)
        doc = ezdxf.read(io.StringIO(content.decode(), newline=None))
        self.assertFalse(doc.audit().has_errors)
        self.assertEqual(doc.units, ezdxf.units.M)
        lines = list(doc.modelspace())
        self.assertEqual([line.dxftype() for line in lines], ["LINE", "LINE"])
        self.assertNotEqual(lines[0].dxf.layer, lines[1].dxf.layer)
        for line, member in zip(lines, members):
            np.testing.assert_equal([line.dxf.start, line.dxf.end], member.ends)
            self.assertEqual(
                line.get_xdata("ROBOT_IFC")[0].value, f"BARRA={member.number}"
            )

    def test_layers_and_drawing_extents_for_autocad(self):
        sections = ["W250x18,5", "W250x18,5", "W250x18.5", "2 L70x5", "A|B"]
        data = write_dxf([
            Axis(str(i), section, [((i, 0, 0), (i, 3, 2))])
            for i, section in enumerate(sections)
        ])
        self.assertTrue(data.endswith(b"EOF\r\n"))
        doc = ezdxf.read(io.StringIO(data.decode(), newline=None))
        self.assertFalse(doc.audit().has_errors)
        lines = list(doc.modelspace())
        names = [line.dxf.layer for line in lines]
        self.assertEqual(names, [
            "EIXO_W250x18.5", "EIXO_W250x18.5", "EIXO_W250x18.5_2",
            "EIXO_2_L70x5", "EIXO_A_B",
        ])
        self.assertEqual(doc.header["$EXTMIN"], (0, 0, 0))
        self.assertEqual(doc.header["$EXTMAX"], (4, 3, 2))
        for line, section in zip(lines, sections, strict=True):
            self.assertIn(line.dxf.layer, doc.layers)
            self.assertEqual(line.get_xdata("ROBOT_IFC")[1].value, "SECAO=" + section)

    def test_explicit_axis_priority_and_units(self):
        for schema in ("IFC4", "IFC2X3"):
            model = unit.convert_file_length_units(example(schema), "MILLIMETER")
            frame = from_ifc(model)["físico"]
            self.assertEqual(
                (len(frame.axes), frame.inferred, frame.skipped), (10, 0, [])
            )
            np.testing.assert_allclose(
                frame.axes[5].segments[0], [(0, 3, 3), (4, 3, 3)], atol=1e-12
            )

    def test_only_simple_extrusions_can_supply_missing_axes(self):
        model = example()
        objects = model.by_type("IfcMember")
        for obj in objects:
            obj.Representation.Representations = [obj.Representation.Representations[1]]
        body = objects[0].Representation.Representations[0]
        solid = body.Items[0]
        body.Items = [solid, solid]
        mm = unit.convert_file_length_units(model, "MILLIMETER")
        frame = from_ifc(mm)["físico"]
        self.assertEqual(
            (frame.inferred, len(frame.axes), len(frame.skipped)), (9, 9, 1)
        )
        # The fillet-free L in this fixture is unsymmetrical about its reference point.
        got = frame.axes[-1].segments[0]
        self.assertGreater(abs(got[0][0] - 4), 0.001)
        np.testing.assert_allclose(got[1] - got[0], (0, 3, 3), atol=1e-12)
        meters = from_ifc(model)["físico"].axes[-1]
        np.testing.assert_allclose(got, meters.segments[0], atol=1e-12)

    def test_map_and_analytical_axis(self):
        model = example()
        make = model.create_entity
        obj = model.by_type("IfcMember")[5]
        ax, body = obj.Representation.Representations
        origin = make("IfcAxis2Placement3D", make("IfcCartesianPoint", (1.0, 2.0, 3.0)))
        source = make("IfcRepresentationMap", origin, body)
        operator = make(
            "IfcCartesianTransformationOperator3D",
            LocalOrigin=make("IfcCartesianPoint", (5.0, 7.0, 11.0)),
        )
        mapped = make("IfcMappedItem", source, operator)
        rep = make(
            "IfcShapeRepresentation",
            body.ContextOfItems,
            "Body",
            "MappedRepresentation",
            [mapped],
        )
        obj.Representation.Representations = [rep]
        vertices = [
            make("IfcVertexPoint", make("IfcCartesianPoint", p))
            for p in ((0.0, 0.0, 0.0), (0.0, 0.0, 4.0))
        ]
        edge = make("IfcEdge", *vertices)
        ref = make(
            "IfcTopologyRepresentation", ax.ContextOfItems, "Reference", "Edge", [edge]
        )
        make(
            "IfcStructuralCurveMember",
            GlobalId=ifcopenshell.guid.new(),
            ObjectPlacement=obj.ObjectPlacement,
            Representation=make("IfcProductDefinitionShape", Representations=[ref]),
        )
        sets = from_ifc(model)
        self.assertEqual(set(sets), {"físico", "analítico"})
        np.testing.assert_allclose(
            sets["analítico"].axes[0].segments[0], [(0, 3, 3), (4, 3, 3)]
        )
        g = ifcopenshell.geom.settings()
        g.set("use-world-coords", True)
        geom = ifcopenshell.geom.create_shape(g, obj, rep)
        vs = shape.get_vertices(geom.geometry)
        # A symmetric I-section has its centroidal midpoint at its bounding-box center.
        np.testing.assert_allclose(
            np.mean(sets["físico"].axes[5].segments[0], axis=0),
            (vs.min(axis=0) + vs.max(axis=0)) * 0.5,
            atol=1e-10,
        )

    def test_polyline_and_unsupported_curve(self):
        model = example()
        obj = model.by_type("IfcMember")[0]
        axis = obj.Representation.Representations[0]
        make = model.create_entity
        pts = make(
            "IfcCartesianPointList3D",
            [(0.0, 0.0, 0.0), (0.0, 1.0, 1.0), (0.0, 0.0, 3.0)],
        )
        curve = make(
            "IfcIndexedPolyCurve", pts, [make("IfcLineIndex", (1, 2, 3))], False
        )
        axis.Items = [curve]
        result = from_ifc(model)["físico"]
        self.assertEqual(len(result.axes[0].segments), 2)
        curve.Segments = [make("IfcArcIndex", (1, 2, 3))]
        result = from_ifc(model)["físico"]
        self.assertEqual(
            (len(result.axes), result.inferred, len(result.skipped)), (9, 0, 1)
        )
