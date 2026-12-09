"""IFC physical coordination export in metres for straight member axes."""

import math
import time
import uuid
from collections import defaultdict
from functools import lru_cache

import ifcopenshell as ifc
import numpy as np

from robot import outline_parts


EXPORT_SCHEMAS = ("IFC4", "IFC2X3")


def export_ifc(members, title, model_key, schema="IFC4"):
    if schema not in EXPORT_SCHEMAS:
        raise ValueError(f"Versão IFC não suportada: {schema}")
    is_2x3 = schema == "IFC2X3"
    f = ifc.file(schema=schema)
    make = f.create_entity
    namespace = uuid.uuid5(uuid.NAMESPACE_URL, "robot-ifc/" + model_key)

    def gid(key):
        return ifc.guid.compress(uuid.uuid5(namespace, str(key)).hex)

    def point(v):
        return make("IfcCartesianPoint", tuple(map(float, v)))

    def direction(v):
        return make("IfcDirection", tuple(map(float, v)))

    origin = point((0, 0, 0))
    identity = make("IfcAxis2Placement3D", origin)
    z = direction((0, 0, 1))
    ctx = make(
        "IfcGeometricRepresentationContext",
        ContextType="Model",
        CoordinateSpaceDimension=3,
        Precision=1e-7,
        WorldCoordinateSystem=identity,
    )

    def context(name):
        return make(
            "IfcGeometricRepresentationSubContext",
            ContextIdentifier=name,
            ContextType="Model",
            ParentContext=ctx,
            TargetView="MODEL_VIEW",
        )

    body, axis = context("Body"), context("Axis")
    units = make(
        "IfcUnitAssignment",
        [
            make("IfcSIUnit", UnitType=t, Name=u)
            for t, u in (
                ("LENGTHUNIT", "METRE"),
                ("AREAUNIT", "SQUARE_METRE"),
                ("VOLUMEUNIT", "CUBIC_METRE"),
                ("PLANEANGLEUNIT", "RADIAN"),
            )
        ],
    )
    project = make(
        "IfcProject",
        GlobalId=gid("project"),
        Name=title,
        RepresentationContexts=[ctx],
        UnitsInContext=units,
    )
    container = project
    parent_place = None
    for kind, name in (
        ("IfcSite", "Local"),
        ("IfcBuilding", title),
        ("IfcBuildingStorey", "Modelo estrutural"),
    ):
        parent_place = make("IfcLocalPlacement", parent_place, identity)
        child = make(
            kind,
            GlobalId=gid(kind),
            Name=name,
            ObjectPlacement=parent_place,
            CompositionType="ELEMENT",
        )
        make(
            "IfcRelAggregates",
            GlobalId=gid("rel/" + kind),
            RelatingObject=container,
            RelatedObjects=[child],
        )
        container = child

    @lru_cache(None)
    def profile(name, code):
        verts, segments = [], []

        def put(p):
            for i, old in enumerate(verts, 1):
                if math.dist(p, old) < 2e-8:
                    return i
            verts.append(tuple(p))
            return len(verts)

        @lru_cache(None)
        def vertex(index):
            return point(verts[index - 1])

        def line(a, b):
            if a and a != b:
                if is_2x3:
                    edge = make("IfcPolyline", [vertex(a), vertex(b)])
                    segments.append(
                        make("IfcCompositeCurveSegment", "CONTINUOUS", True, edge)
                    )
                else:
                    segments.append(make("IfcLineIndex", (a, b)))

        last = None
        for op, vals in outline_parts(code):
            if op == "L":
                now = put(vals)
                line(last, now)
                last = now
            else:
                x, y, r, p, s = vals
                if r < 1e-9:
                    now = put((x, y))
                    line(last, now)
                    last = now
                    continue

                def arc(t):
                    return put((x + r * math.cos(t), y + r * math.sin(t)))

                a, mid, b = (arc(p + t * s) for t in (0, 0.5, 1))
                line(last, a)
                if len({a, mid, b}) < 3:
                    raise ValueError("Arco degenerado na seção " + name)
                if is_2x3:
                    circle = make(
                        "IfcCircle", make("IfcAxis2Placement2D", point((x, y))), r
                    )
                    # The circle trim follows its positive direction. Reverse the
                    # composite segment for clockwise fillets in the Robot contour.
                    first, final = (a, b) if s > 0 else (b, a)
                    edge = make(
                        "IfcTrimmedCurve",
                        circle,
                        [vertex(first)],
                        [vertex(final)],
                        True,
                        "CARTESIAN",
                    )
                    segments.append(
                        make("IfcCompositeCurveSegment", "CONTINUOUS", s > 0, edge)
                    )
                else:
                    segments.append(make("IfcArcIndex", (a, mid, b)))
                last = b
        line(last, 1)
        if is_2x3:
            curve = make("IfcCompositeCurve", segments, False)
        else:
            curve = make(
                "IfcIndexedPolyCurve",
                make("IfcCartesianPointList2D", verts),
                segments,
                False,
            )
        return make(
            "IfcArbitraryClosedProfileDef",
            ProfileType="AREA",
            ProfileName=name,
            OuterCurve=curve,
        )

    @lru_cache(None)
    def material(name):
        return make("IfcMaterial", Name=name)

    groups = defaultdict(list)
    all_parts = []
    for m in members:
        a, b = np.array(m.ends)
        length = float(np.linalg.norm(b - a))
        x = (b - a) / length
        if np.linalg.norm(x[:2]) < 2e-6:
            ref = np.array([0.0, 1.0, 0.0])
            y = ref - x * np.dot(ref, x)
        else:
            y = np.cross([0, 0, 1], x)
        y /= np.linalg.norm(y)
        y = y * math.cos(m.gamma) + np.cross(x, y) * math.sin(m.gamma)
        basis = make("IfcAxis2Placement3D", point(a), direction(x), direction(y))
        swept = profile(m.section, m.outline)
        solid = make("IfcExtrudedAreaSolid", swept, identity, z, length)
        reps = [
            make(
                "IfcShapeRepresentation",
                axis,
                "Axis",
                "GeometricCurveSet" if is_2x3 else "Curve3D",
                [make("IfcPolyline", [origin, point((0, 0, length))])],
            ),
            make("IfcShapeRepresentation", body, "Body", "SweptSolid", [solid]),
        ]
        obj = make(
            "IfcMember",
            GlobalId=gid(f"bar/{m.number}"),
            Name=f"Barra {m.number} · {m.section}",
            ObjectPlacement=make("IfcLocalPlacement", parent_place, basis),
            Representation=make("IfcProductDefinitionShape", Representations=reps),
            Tag=str(m.number),
            **({} if is_2x3 else {"PredefinedType": "MEMBER"}),
        )
        fields = [
            ("Número da barra", "IfcInteger", m.number),
            ("Nó inicial", "IfcInteger", m.nodes[0]),
            ("Nó final", "IfcInteger", m.nodes[1]),
            ("Seção no Robot", "IfcLabel", m.section),
            ("Material no Robot", "IfcLabel", m.material),
            ("Comprimento do eixo", "IfcLengthMeasure", length),
            ("Ângulo gama (graus)", "IfcReal", math.degrees(m.gamma)),
            ("Apoio inicial", "IfcLabel", m.supports[0]),
            ("Apoio final", "IfcLabel", m.supports[1]),
            ("Liberação da barra", "IfcLabel", m.release),
            ("Liberações iniciais", "IfcLabel", m.freedoms[0]),
            ("Liberações finais", "IfcLabel", m.freedoms[1]),
        ]
        props = [
            make("IfcPropertySingleValue", Name=n, NominalValue=make(t, v))
            for n, t, v in fields
            if v != ""
        ]
        ps = make(
            "IfcPropertySet",
            GlobalId=gid(f"ps/{m.number}"),
            Name="Robot Structural Analysis",
            HasProperties=props,
        )
        make(
            "IfcRelDefinesByProperties",
            GlobalId=gid(f"pr/{m.number}"),
            RelatedObjects=[obj],
            RelatingPropertyDefinition=ps,
        )
        all_parts.append(obj)
        groups[(swept, m.material)].append(obj)
    for i, ((p, mat), objects) in enumerate(groups.items()):
        if is_2x3:
            if not mat:
                continue
            assignment = material(mat)
        else:
            mp = make(
                "IfcMaterialProfile",
                Name=p.ProfileName,
                Profile=p,
                Material=material(mat) if mat else None,
            )
            group = make(
                "IfcMaterialProfileSet", Name=p.ProfileName, MaterialProfiles=[mp]
            )
            assignment = make("IfcMaterialProfileSetUsage", ForProfileSet=group)
        make(
            "IfcRelAssociatesMaterial",
            GlobalId=gid(f"mat/{i}"),
            RelatedObjects=objects,
            RelatingMaterial=assignment,
        )
    make(
        "IfcRelContainedInSpatialStructure",
        GlobalId=gid("contain"),
        RelatedElements=all_parts,
        RelatingStructure=container,
    )
    if is_2x3:
        org = make("IfcOrganization", Name="Robot IFC")
        user = make(
            "IfcPersonAndOrganization",
            make("IfcPerson", FamilyName="Conversor Robot IFC"),
            org,
        )
        application = make("IfcApplication", org, "1", "Robot IFC", "robot-ifc")
        history = make(
            "IfcOwnerHistory",
            OwningUser=user,
            OwningApplication=application,
            ChangeAction="ADDED",
            CreationDate=int(time.time()),
        )
        for entity in f.by_type("IfcRoot"):
            entity.OwnerHistory = history
    f.header.file_name.name = title + ("_IFC2x3.ifc" if is_2x3 else ".ifc")
    f.header.file_name.originating_system = "Robot IFC / IfcOpenShell"
    return f
