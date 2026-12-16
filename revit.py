"""Direct RV6 member exchange with the Revit 2024 add-in, without IFC."""

import math
import re
import xml.etree.ElementTree as ET
from functools import lru_cache

from robot import outline_parts


def _vertices(code):
    """Return a section polyline in mm, including the tangent ends of fillets."""
    points = []
    for op, values in outline_parts(code):
        x, y = values[:2]
        if op == "L" or values[2] == 0:
            points.append((x * 1000, y * 1000))
        else:
            r, start, sweep = values[2:]
            if r < 0 or abs(sweep) > math.tau + 1e-6:
                raise ValueError("Arco incompatível.")
            steps = max(1, math.ceil(abs(sweep) / (math.pi / 36)))
            for i in range(steps + 1):
                a = start + sweep * i / steps
                points.append(
                    ((x + r * math.cos(a)) * 1000, (y + r * math.sin(a)) * 1000)
                )
    return points


def _cut(points, axis, value):
    """Intersect an internal scan line with the closed section boundary."""
    intersections = []
    for prev, curr in zip(points[-1:] + points[:-1], points):
        a, b = prev[axis], curr[axis]
        if min(a, b) <= value < max(a, b):
            t = (value - a) / (b - a)
            intersections.append(prev[1 - axis] * (1 - t) + curr[1 - axis] * t)
    return sorted(intersections)


def _measure(code):
    # The web occupies one interval at mid-depth. Probe outside that web
    # to distinguish two flanges (I or channel) from one (angle).
    points = _vertices(code)
    xs, ys = zip(*points)
    left, right, low, high = min(xs), max(xs), min(ys), max(ys)
    h, b = high - low, right - left
    web = _cut(points, 1, low + h / 2)
    if len(web) != 2 or not (0 < web[1] - web[0] < b / 2):
        raise ValueError("Alma não identificada.")
    tw = web[1] - web[0]
    centered = abs(web[0] + web[1] - left - right) < 0.05
    if not centered and abs(web[0] - left) > 0.05:
        raise ValueError("Alma excêntrica ou seção invertida.")
    flanges = _cut(points, 0, left + b * (0.75 if centered else 0.5))
    if not flanges or abs(flanges[0] - low) > 0.05:
        raise ValueError("Aba inferior não reconhecida.")
    tf = flanges[1] - low if len(flanges) >= 2 else 0
    if not 0 < tf < h / 2:
        raise ValueError("Espessura incompatível.")
    if len(flanges) == 2 and not centered:
        shape = "L"
    elif (
        len(flanges) == 4
        and abs(flanges[-1] - high) < 0.05
        and abs(high - flanges[2] - tf) < 0.1
    ):
        if centered:
            other = _cut(points, 0, left + b * 0.25)
            if len(other) != 4 or any(abs(a - c) > 0.1 for a, c in zip(flanges, other)):
                raise ValueError("Mesas assimétricas.")
        shape = "W" if centered else "U"
    else:
        raise ValueError("Contorno incompatível.")
    return shape, (h, b, tw, tf)


@lru_cache(maxsize=512)
def section_geometry(name, outline, section_dims):
    """Use measured topology, checking RV6 nominal dimensions before matching."""
    nominal = tuple(v * 1000 for v in section_dims)
    if len(nominal) != 4 or not all(math.isfinite(v) and v > 0 for v in nominal):
        nominal = ()
    try:
        shape, measured = _measure(outline)
    except (ValueError, OverflowError):
        return "?", nominal or (0,) * 4, "Contorno sem correspondência automática."
    warning = ""
    if nominal:
        # Rolled channels can have sloped flanges. Check tf at mid-width with
        # a larger tolerance, keeping the catalogue thickness for matching.
        limits = (0.2, 0.2, 0.15, 1.0 if shape == "U" else 0.15)
        if any(abs(a - b) > tol for a, b, tol in zip(nominal, measured, limits)):
            warning = "Dimensões do catálogo RTD divergem do contorno da seção."
    dims = nominal or measured
    if shape == "L":
        # Only interpret unambiguous metric leg x leg x thickness designations.
        match = re.fullmatch(
            r"L\s*(\d+(?:\.\d+)?)\s*[x×]\s*(\d+(?:\.\d+)?)\s*[x×]\s*(\d+(?:\.\d+)?)",
            name.strip().replace(",", "."),
            re.IGNORECASE,
        )
        if match:
            leg1, leg2, thick = map(float, match.groups())
            if min(leg1, leg2) >= 10 and (
                abs(thick - measured[2]) > 0.3 or abs(thick - measured[3]) > 0.3
            ):
                warning = (
                    f"O nome indica {thick:g} mm e a geometria indica "
                    f"{measured[2]:g} mm. Confirme a espessura."
                )
    return shape, dims, warning


def member_role(member):
    a, b = member.ends
    # Ignore sub-millimetric coordinate noise (0.01 mm) for classification.
    if math.dist(a[:2], b[:2]) <= 1e-5:
        return "column"
    group = re.sub(r"[^A-Z]", "", member.design_label.upper())
    if abs(a[2] - b[2]) > 1e-5 or group in {
        "CVH", "CVHORIZ", "CVHORIZONTAL", "CVVERT", "CONTRAVENTAMENTO", "BRACE"
    }:
        return "brace"
    return "beam"


def _number(value):
    if not math.isfinite(value):
        raise ValueError("Valor não finito no modelo.")
    return format(value, ".15g")


def _text(value):
    # XML 1.0 cannot encode control characters found in some legacy labels.
    return re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]", "", value)


def export_revit(members, title, model_key, prefix=""):
    """Serialize original axes in mm and gamma in radians, grouping by role."""
    root = ET.Element(
        "RobotRevit", version="1", units="mm", source=model_key,
        title=_text(title), prefix=_text(prefix.strip()),
    )
    profiles = ET.SubElement(root, "Profiles")
    bars = ET.SubElement(root, "Bars")
    groups = {}
    seen = set()
    for member in members:
        if member.number in seen or math.dist(*member.ends) < 1e-8:
            raise ValueError(f"Barra repetida ou de comprimento nulo: {member.number}.")
        seen.add(member.number)
        role = member_role(member)
        shape, dims, warning = section_geometry(
            member.section, member.outline, member.section_dims
        )
        # Preserve distinct unrecognised sections even when names coincide.
        key = (member.section, role, shape, dims, warning, member.outline)
        if key not in groups:
            groups[key] = ET.SubElement(
                profiles, "Profile", id=f"p{len(groups) + 1}",
                name=_text(member.section), role=role, shape=shape,
                **dict(zip(("h", "b", "tw", "tf"), map(_number, dims))),
                warning=warning, count="0",
            )
        profile = groups[key]
        profile.set("count", str(int(profile.get("count")) + 1))
        coords = {
            axis + str(i): _number(value * 1000)
            for i, point in enumerate(member.ends, 1)
            for axis, value in zip("xyz", point, strict=True)
        }
        ET.SubElement(
            bars, "Bar", id=str(member.number), profile=profile.get("id"),
            n1=str(member.nodes[0]), n2=str(member.nodes[1]), **coords,
            gamma=_number(member.gamma), material=_text(member.material),
        )
    if not seen:
        raise ValueError("O modelo não contém barras para o Revit.")
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)
