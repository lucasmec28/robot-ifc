"""Export straight structural axes as 3D DXF LINE entities in model coordinates."""

import io
import re
from dataclasses import dataclass, field
from functools import lru_cache

import ezdxf
import ifcopenshell.geom as geom
import numpy as np
from ezdxf import bbox, units
from ezdxf.lldxf.const import INVALID_NAME_CHARACTERS
from ifcopenshell.util import element, placement, shape, unit


@dataclass
class Axis:
    member: str
    section: str
    segments: list
    guid: str = ""


@dataclass
class Wireframe:
    axes: list = field(default_factory=list)
    inferred: int = 0
    skipped: list = field(default_factory=list)


def from_robot(members):
    return Wireframe([Axis(str(m.number), m.section, [m.ends]) for m in members])


def _linear(item, depth=0):
    if depth > 40:
        return False
    if item.is_a("IfcPolyline") or item.is_a() == "IfcEdge":
        return True
    if item.is_a("IfcIndexedPolyCurve"):
        return all(seg.is_a("IfcLineIndex") for seg in item.Segments or ())
    if item.is_a("IfcTrimmedCurve"):
        return item.BasisCurve.is_a("IfcLine")
    if item.is_a("IfcEdgeCurve"):
        return item.EdgeGeometry.is_a("IfcLine") or _linear(
            item.EdgeGeometry, depth + 1
        )
    if item.is_a("IfcOrientedEdge"):
        return _linear(item.EdgeElement, depth + 1)
    if item.is_a("IfcMappedItem"):
        children = item.MappingSource.MappedRepresentation.Items
    elif item.is_a("IfcGeometricSet"):
        children = item.Elements
    elif item.is_a("IfcCompositeCurve"):
        children = [seg.ParentCurve for seg in item.Segments]
    elif item.is_a("IfcPath"):
        children = item.EdgeList
    else:
        return False
    return bool(children) and all(_linear(child, depth + 1) for child in children)


def _prism(rep):
    """Only one uncut, constant-section extrusion, including mapped instances."""
    matrix = np.eye(4)
    for _ in range(40):
        if len(rep.Items) != 1:
            break
        item = rep.Items[0]
        if item.is_a() == "IfcExtrudedAreaSolid":
            return item, matrix
        if not item.is_a("IfcMappedItem"):
            break
        transform = placement.get_mappeditem_transformation(item)
        if transform is None:
            break
        matrix = matrix @ transform
        rep = item.MappingSource.MappedRepresentation
    raise ValueError("corpo sem extrusão prismática simples")


def _profile_center(profile, settings):
    # The kernel triangulates the filled profile, including any voids and 2D
    # profile placement. Area weighting also handles unsymmetrical steel sections.
    triangulation = geom.create_shape(settings, profile)
    triangles = shape.get_vertices(triangulation)[shape.get_faces(triangulation)]
    if not len(triangles):
        raise ValueError("seção sem área")
    doubled = np.linalg.norm(
        np.cross(triangles[:, 1] - triangles[:, 0], triangles[:, 2] - triangles[:, 0]),
        axis=1,
    )
    if not np.isfinite(doubled).all() or doubled.sum() <= 0:
        raise ValueError("área de seção inválida")
    return np.average(triangles.mean(axis=1), axis=0, weights=doubled)


def _segments(obj, reps, settings):
    if (
        len(reps) != 1
        or not reps[0].Items
        or not all(_linear(i) for i in reps[0].Items)
    ):
        raise ValueError("eixo curvo, ambíguo ou com representação incompatível")
    geometry = geom.create_shape(settings, obj, reps[0])
    vertices = shape.get_vertices(geometry.geometry)
    edges = shape.get_edges(geometry.geometry)
    return vertices[edges]


def _extrusion_axis(obj, reps, center, scale):
    if len(reps) != 1 or getattr(obj, "HasOpenings", ()):
        raise ValueError("corpo ausente, múltiplo ou recortado")
    solid, transform = _prism(reps[0])
    matrix = placement.get_local_placement(obj.ObjectPlacement) @ transform
    if solid.Position:
        matrix = matrix @ placement.get_axis2placement(solid.Position)
    p = center(solid.SweptArea) / scale
    direction = np.array(solid.ExtrudedDirection.DirectionRatios)
    q = p + direction / np.linalg.norm(direction) * solid.Depth
    return (
        np.array([p, q]) @ matrix[:3, :3].T + matrix[:3, 3]
    ) * scale, solid.SweptArea.ProfileName


def from_ifc(model):
    scale = unit.calculate_unit_scale(model)
    settings = geom.settings()
    settings.set("use-world-coords", True)
    settings.set("dimensionality", geom.ifcopenshell_wrapper.CURVES_SURFACES_AND_SOLIDS)
    center = lru_cache(maxsize=1024)(lambda profile: _profile_center(profile, settings))
    physical = [
        obj
        for kind in ("IfcBeam", "IfcColumn", "IfcMember", "IfcPile")
        for obj in model.by_type(kind)
    ]

    def representations(obj):
        return getattr(obj.Representation, "Representations", ()) or ()

    def identifier(rep):
        return (rep.RepresentationIdentifier or "").lower()

    physical.extend(
        obj
        for obj in model.by_type("IfcBuildingElementProxy")
        if any(identifier(rep) == "axis" for rep in representations(obj))
    )
    curves = model.by_type("IfcStructuralCurveMember")
    results = {}
    for name, members in (("físico", physical), ("analítico", curves)):
        if not members:
            continue
        result = Wireframe()
        for obj in members:
            tag = getattr(obj, "Tag", None) or obj.Name or f"#{obj.id()}"
            try:
                reps = representations(obj)
                explicit = [r for r in reps if identifier(r) == "axis"]
                if not explicit and name == "analítico":
                    explicit = [
                        r
                        for r in reps
                        if identifier(r) == "reference"
                        or r.is_a("IfcTopologyRepresentation")
                    ]
                section = ""
                if explicit:
                    segments = _segments(obj, explicit, settings)
                elif name == "físico":
                    line, section = _extrusion_axis(
                        obj, [r for r in reps if identifier(r) == "body"], center, scale
                    )
                    segments = np.array([line])
                else:
                    raise ValueError("eixo analítico ausente")
                if not len(segments) or not np.isfinite(segments).all():
                    raise ValueError("eixo sem coordenadas válidas")
                segments = [
                    seg for seg in segments if np.linalg.norm(seg[1] - seg[0]) > 1e-10
                ]
                if not segments:
                    raise ValueError("eixo de comprimento nulo")
                rp = element.get_pset(obj, "Robot Structural Analysis") or {}
                section = rp.get("Seção no Robot") or section
                if not section:
                    for rep in reps:
                        if identifier(rep) == "body":
                            try:
                                solid, _ = _prism(rep)
                                section = solid.SweptArea.ProfileName
                            except ValueError:
                                pass
                            break
                result.axes.append(
                    Axis(
                        str(rp.get("Número da barra", tag)),
                        section or "",
                        segments,
                        obj.GlobalId,
                    )
                )
                if not explicit:
                    result.inferred += 1
            except (
                ValueError,
                RuntimeError,
                TypeError,
                AttributeError,
                IndexError,
                NotImplementedError,
            ) as exc:
                result.skipped.append(f"{tag} (#{obj.id()}): {exc}")
        results[name] = result
    return results


# AutoCAD also rejects commas and vertical bars in layer names. Preserve the
# source designation separately in XDATA, including its decimal separator.
_INVALID_LAYER = re.compile(
    "[" + re.escape(INVALID_NAME_CHARACTERS) + r"|\x00-\x20\x7f]"
)
_LAYER_COLORS = (7, 3, 4, 5, 6, 2, 1, 30, 90, 140, 200, 230, 50, 110, 160, 22, 74, 132, 212)


def write_dxf(axes):
    doc = ezdxf.new("R2010", units=units.M)
    doc.appids.new("ROBOT_IFC")
    msp = doc.modelspace()
    layers = {}

    def layer_for(section):
        if section not in layers:
            label = (section or "").strip().replace(",", ".") or "SEM_SECAO"
            base = "EIXO_" + _INVALID_LAYER.sub("_", label)[:160]
            name = base
            n = 1
            while name in doc.layers:
                n += 1
                name = f"{base}_{n}"
            color = _LAYER_COLORS[len(layers) % len(_LAYER_COLORS)]
            doc.layers.new(name, dxfattribs={"color": color})
            layers[section] = name
        return layers[section]

    for axis in axes:
        meta = [
            ("BARRA", axis.member),
            ("SECAO", axis.section),
            ("IFC_GUID", axis.guid),
        ]
        data = [
            (
                1000,
                (k + "=" + re.sub(r"[\x00-\x1f\x7f]", " ", v))
                .encode("utf-8")[:250]
                .decode("utf-8", "ignore"),
            )
            for k, v in meta
            if v
        ]
        layer = layer_for(axis.section)
        for start, end in axis.segments:
            line = msp.add_line(start, end, dxfattribs={"layer": layer})
            if data:
                line.set_xdata("ROBOT_IFC", data)
    box = bbox.extents(msp, fast=True)
    if box.has_data:
        msp.reset_extents(box.extmin, box.extmax)
        # ezdxf skips the header update when either corner is (0, 0, 0).
        doc.header["$EXTMIN"] = box.extmin
        doc.header["$EXTMAX"] = box.extmax
        height = max(box.size.y, box.size.x / 1.34) or box.size.z or 1.0
        doc.set_modelspace_vport(height * 1.1, box.center.xy)
    buf = io.StringIO(newline="\r\n")
    doc.write(buf)
    return buf.getvalue().encode("utf-8")
