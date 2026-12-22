"""RV6 section geometry for profiles without an SO contour."""

import math
from dataclasses import dataclass

import numpy as np


DRAWING_TYPES = {(0, 0, kind) for kind in (1, 2, 6, 20, 38)}


def parametric_profile(flags, mechanics, dimensions):
    """Return the IFC profile class and its arguments in metres, or None.

    SBFLG and SBMEC belong to the shape slot, SRDIM to the dimension slot.
    Only accept known layouts with consistent bounds, centroid and area.
    """
    if not mechanics or not dimensions or len(mechanics) < 12 or len(dimensions) < 18:
        return None
    h, b, tw, tf = dimensions[14:18]
    if flags == (0, 2, 94) and h > 0 and 0 < tw < b and tf > 0:
        # This RV6 layout stores clear web height, not overall depth.
        area = h * tw + 2 * b * tf
        h += 2 * tf
        profile = "IfcIShapeProfileDef", (b, h, tw, tf)
    elif flags == (0, 5, 92) and tw == tf == 0:
        area = b * h
        profile = "IfcRectangleProfileDef", (b, h)
    elif flags == (0, 1, 91) and 0 < tw == tf < min(b, h) / 2:
        area = b * h - (b - 2 * tw) * (h - 2 * tw)
        profile = "IfcRectangleHollowProfileDef", (b, h, tw)
    elif flags == (0, 4, 101) and b == h == tf == 0:
        b = h = 2 * tw  # Solid rod stores radius in the third field.
        area = math.pi * tw * tw
        profile = "IfcCircleProfileDef", (tw,)
    elif flags == (0, 0, 44) and b == h and tw == tf == 0:
        area = math.pi * b * b / 4
        profile = "IfcCircleProfileDef", (b / 2,)
    elif flags == (0, 0, 36) and b == h and 0 < tw == tf < b / 2:
        area = math.pi * (b - tw) * tw
        profile = "IfcCircleHollowProfileDef", (b / 2, tw)
    else:
        return None

    if not all(math.isfinite(x) and x > 0 for x in (b, h, area)):
        return None
    x, y = b / 2, h / 2
    bounds = (b, h, x, y, x, y, x, x, y, y)
    recorded = (*mechanics[6:12], *dimensions[7:11])
    if not all(math.isclose(a, b) for a, b in zip(bounds, recorded, strict=True)):
        return None
    # Circular tube catalogues round their tabulated area independently.
    tolerance = 0.004 if flags == (0, 0, 36) else 1e-8
    if not math.isclose(mechanics[0], dimensions[1]) or not math.isclose(
        mechanics[0], area, rel_tol=tolerance
    ):
        return None
    return profile


@dataclass(frozen=True)
class SectionDrawing:
    """Closed, disjoint solid outlines decoded from RV6 SH records."""

    loops: tuple
    area: float


def _fillet(a, b, c, d, radius):
    """Recover a quarter arc from tangent edges a-b, c-d and a catalogue radius."""

    def unit(p, q):
        length = math.dist(p, q)
        if length < 1e-9:
            raise ValueError("Tangente de comprimento nulo.")
        return (q[0] - p[0]) / length, (q[1] - p[1]) / length

    u, v = unit(a, b), unit(c, d)
    center = (b[0] + radius * v[0], b[1] + radius * v[1])
    end = (center[0] + radius * u[0], center[1] + radius * u[1])
    if abs(u[0] * v[0] + u[1] * v[1]) > 1e-6 or math.dist(end, c) > 1e-8:
        raise ValueError("Raio incompatível com as tangentes.")
    start = math.atan2(-v[1], -v[0])
    sweep = math.copysign(math.pi / 2, u[0] * v[1] - u[1] * v[0])
    return "A", (*center, radius, start, sweep)


def drawing_profile(rows, scale, kind, dimensions):
    # SHRC2 uses a 100-unit square centered on the section reference point.
    # D starts a loop, T continues it. Rounded corners store both tangencies.
    root, toe = dimensions[18:20]
    if not all(math.isfinite(x) and x >= 0 for x in (scale, root, toe)) or not scale:
        raise ValueError("Escala ou raio inválido.")
    if kind == 20:  # I with parallel flanges
        size, arcs = 17, {i: root for i in (3, 5, 11, 13)}
    elif kind in (1, 2, 6):  # single or paired angles
        size, arcs = 10, {2: toe, 4: root, 6: toe}
    elif kind == 38 and root == toe == 0:  # channel with sloped flanges
        size, arcs = 13, {i: 0 for i in (2, 4, 6, 8)}
    else:
        raise ValueError(f"Tipo de seção SH não suportado ({kind}).")
    if len(rows) != size * (2 if kind == 6 else 1):
        raise ValueError("Quantidade inesperada de pontos.")
    loops, bounds = [], []
    vertices = []
    area = 0.0
    for offset in range(0, len(rows), size):
        points = []
        for j, (x, y, op) in enumerate(rows[offset : offset + size]):
            p = ((x - 50) * scale / 100, (y - 50) * scale / 100)
            if op != ord("T" if j else "D") or not all(map(math.isfinite, p)):
                raise ValueError("Ponto de contorno inválido.")
            points.append(p)
        if math.dist(points[0], points[-1]) > 1e-8:
            raise ValueError("Contorno aberto.")
        # Type 2 uses the principal axes of an equal-leg angle. Rotate only
        # for the dimension check, never the stored geometry.
        xy = np.asarray(points)
        vertices.extend(points)
        if kind == 2:
            xy = xy @ np.array([[1, 1], [-1, 1]]) / math.sqrt(2)
        bounds.append((xy.min(axis=0), xy.max(axis=0)))
        # Signed polygon area with circular segments replacing tangent chords.
        signed = sum(
            x * v - u * y for (x, y), (u, v) in zip(points, points[1:])
        ) / 2
        parts = []
        for j, p in enumerate(points[:-1]):
            if j in arcs:
                if arcs[j]:
                    arc = _fillet(*points[j - 1 : j + 3], arcs[j])
                    parts.append(arc)
                    sweep = arc[1][-1]
                    signed += arcs[j] ** 2 * (sweep - math.sin(sweep)) / 2
                elif math.dist(p, points[j + 1]) > 1e-8:
                    raise ValueError("Canto sem raio incompatível com o desenho.")
            else:
                parts.append(("L", p))
        if not math.isfinite(signed) or abs(signed) < 1e-12:
            raise ValueError("Área de seção inválida.")
        area += abs(signed)
        loops.append(tuple(parts))
    if len(bounds) == 2:
        left, right = sorted(bounds, key=lambda box: box[0][0])
        if left[1][0] >= right[0][0]:
            raise ValueError("Cantoneiras sem separação confirmada.")
    low, high = zip(*bounds)
    span = np.max(high, axis=0) - np.min(low, axis=0)
    h, b = dimensions[14:16]
    if not np.allclose(span, (b, h), rtol=0, atol=1e-6):
        raise ValueError("Dimensões do desenho incompatíveis com a seção.")
    # Also check the reference point. On principal-axis angles the extreme
    # right point can be inside a fillet, beyond the two tangent endpoints.
    xmax, xmin, ymax, ymin = dimensions[7:11]
    x, y = zip(*vertices)
    if (not np.allclose((-min(x), max(y), -min(y)), (xmin, ymax, ymin), rtol=0, atol=1e-6)
            or (kind != 2 and not math.isclose(max(x), xmax, abs_tol=1e-6))):
        raise ValueError("Centro do desenho incompatível com a seção.")
    return SectionDrawing(tuple(loops), area)
