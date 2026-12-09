"""Tessellate physical IFC elements and keep source identifiers separate from geometry."""

import gzip
import json
from pathlib import Path
from tempfile import TemporaryDirectory

import ifcopenshell
import ifcopenshell.geom
import numpy as np
from ifcopenshell.util import element, placement, shape, unit

ROOT = Path(__file__).parent


def read_ifc(data):
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / "modelo.ifc"
        path.write_bytes(data)
        return ifcopenshell.open(str(path))


def axis_points(obj, scale):
    matrix = placement.get_local_placement(obj.ObjectPlacement)
    for rep in obj.Representation.Representations:
        if (rep.RepresentationIdentifier or "").lower() != "axis" or len(
            rep.Items
        ) != 1:
            continue
        curve = rep.Items[0]
        if curve.is_a("IfcPolyline"):
            pts = [p.Coordinates for p in curve.Points]
        elif curve.is_a("IfcIndexedPolyCurve") and not curve.Segments:
            pts = curve.Points.CoordList
        else:
            continue
        if len(pts) == 2:

            def world(p):
                v = np.zeros(3)
                v[: len(p)] = p
                return ((matrix[:3, :3] @ v + matrix[:3, 3]) * scale).tolist()

            return [world(p) for p in pts]
    return []


def material_profile(obj):
    mat = element.get_material(obj)
    groups = getattr(mat, "ForProfileSet", mat)
    profiles = getattr(groups, "MaterialProfiles", ()) or ()
    names = []
    for mp in profiles:
        name = getattr(mp.Profile, "ProfileName", None)
        if name and name not in names:
            names.append(name)
    if not names:
        for rep in obj.Representation.Representations:
            for item in rep.Items:
                name = getattr(getattr(item, "SweptArea", None), "ProfileName", None)
                if name and name not in names:
                    names.append(name)
    materials = ", ".join(
        dict.fromkeys(
            m.Name for m in element.get_materials(obj) if getattr(m, "Name", None)
        )
    )
    return " + ".join(names), materials


def extract(f, title):
    settings = ifcopenshell.geom.settings()
    settings.set("use-world-coords", True)
    scale = unit.calculate_unit_scale(f)
    members, skipped = [], []
    vertices_count = 0
    for obj in f.by_type("IfcElement"):
        if not obj.Representation or obj.is_a("IfcFeatureElementSubtraction"):
            continue
        try:
            raw = ifcopenshell.geom.create_shape(settings, obj)
            vertices = shape.get_vertices(raw.geometry)
            faces = shape.get_faces(raw.geometry)
            if not len(faces) or not np.isfinite(vertices).all():
                skipped.append(obj.id())
                continue
        except (RuntimeError, ValueError):
            skipped.append(obj.id())
            continue
        vertices_count += len(vertices)
        if vertices_count > 1_500_000 or len(members) >= 20000:
            raise ValueError(
                "O modelo excede o limite desta visualização. Exporte um subconjunto do IFC."
            )
        ps = element.get_psets(obj)
        rp = ps.get("Robot Structural Analysis", {})
        axis = axis_points(obj, scale)
        name, mat = material_profile(obj)
        num = rp.get("Número da barra", getattr(obj, "Tag", None))
        props = {
            f"{group} · {key}": str(val)
            for group, fields in ps.items()
            if group != "Robot Structural Analysis"
            for key, val in fields.items()
            if key != "id" and val is not None
        }
        members.append(
            dict(
                key=obj.id(),
                id=str(num) if num is not None else "",
                name=obj.Name or "",
                guid=obj.GlobalId,
                cls=obj.is_a(),
                sec=rp.get("Seção no Robot", name) or "",
                mat=rp.get("Material no Robot", mat) or "",
                ends=axis,
                nodes=[rp.get("Nó inicial"), rp.get("Nó final")],
                supp=[rp.get("Apoio inicial", ""), rp.get("Apoio final", "")],
                release=rp.get("Liberação da barra", ""),
                free=[
                    rp.get("Liberações iniciais", ""),
                    rp.get("Liberações finais", ""),
                ],
                gamma=rp.get("Ângulo gama (graus)"),
                props=props,
                verts=vertices.round(7).ravel().tolist(),
                faces=faces.ravel().tolist(),
            )
        )
    if not members:
        raise ValueError(
            "Nenhum elemento físico com superfícies 3D pôde ser lido neste IFC."
        )
    return dict(title=title, schema=f.schema, members=members, skipped=skipped)


def html_view(scene):
    template = (ROOT / "viewer.html").read_text(encoding="utf8")
    engine = gzip.decompress((ROOT / "vendor/three.min.js.gz").read_bytes()).decode()
    controls = (ROOT / "vendor/orbit.js").read_text(encoding="utf8")
    payload = json.dumps(
        scene, ensure_ascii=True, separators=(",", ":"), allow_nan=False
    ).replace("<", "\\u003c")
    return (
        template.replace("/*THREE_ENGINE*/", engine, 1)
        .replace("/*ORBIT_CONTROLS*/", controls, 1)
        .replace('"__SCENE_DATA__"', payload, 1)
    )
