"""Centered RV6 profiles that can be recovered without an SO contour."""

import math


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
