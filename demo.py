from robot import Member
from exchange import export_ifc


def example(schema="IFC4"):
    nodes = {
        1: (0.0, 0.0, 0.0),
        2: (4.0, 0.0, 0.0),
        3: (0.0, 0.0, 3.0),
        4: (4.0, 0.0, 3.0),
        5: (0.0, 3.0, 0.0),
        6: (4.0, 3.0, 0.0),
        7: (0.0, 3.0, 3.0),
        8: (4.0, 3.0, 3.0),
    }
    beams = [
        (1, 3),
        (2, 4),
        (5, 7),
        (6, 8),
        (3, 4),
        (7, 8),
        (3, 7),
        (4, 8),
        (1, 7),
        (2, 8),
    ]
    i_profile = [
        (-0.08, -0.15),
        (0.08, -0.15),
        (0.08, -0.138),
        (0.004, -0.138),
        (0.004, 0.138),
        (0.08, 0.138),
        (0.08, 0.15),
        (-0.08, 0.15),
        (-0.08, 0.138),
        (-0.004, 0.138),
        (-0.004, -0.138),
        (-0.08, -0.138),
    ]
    angle = [
        (-0.016, -0.016),
        (0.044, -0.016),
        (0.044, -0.010),
        (-0.010, -0.010),
        (-0.010, 0.044),
        (-0.016, 0.044),
    ]
    members = []
    for n, (a, b) in enumerate(beams, 1):
        brace = n > 8
        contour = (
            "(S("
            + "".join(f"(L {x} {y})" for x, y in (angle if brace else i_profile))
            + ") 0 ())"
        )
        members.append(
            Member(
                n,
                (a, b),
                (nodes[a], nodes[b]),
                "L 60 × 6" if brace else "I 300 × 160",
                "Aço",
                contour,
                supports=tuple(
                    "Engastado" if i in (1, 2, 5, 6) else "" for i in (a, b)
                ),
                release="Rotulado-Rotulado" if brace else "",
                freedoms=("RY, RZ", "RY, RZ") if brace else ("", ""),
            )
        )
    return export_ifc(members, "Pórtico de demonstração", "demo-v1", schema)
