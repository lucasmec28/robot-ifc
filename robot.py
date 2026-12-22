"""Read straight Robot RV6 members and their section and restraint labels."""

import io
import math
import re
import struct
from collections import Counter
from dataclasses import dataclass
from functools import lru_cache

import numpy as np
import olefile

from rtd_profiles import DRAWING_TYPES, SectionDrawing, drawing_profile, parametric_profile


@dataclass
class Member:
    number: int
    nodes: tuple
    ends: tuple
    section: str
    material: str
    outline: str | SectionDrawing
    gamma: float = 0.0
    supports: tuple = ("", "")
    release: str = ""
    freedoms: tuple = ("", "")
    # Optional RV6 section dimensions (h, b, tw, tf in metres) and design label.
    section_dims: tuple = ()
    design_label: str = ""
    ifc_profile: tuple = ()
    profile_error: str = ""


class InvalidReference(ValueError):
    """A one-based RV6 reference with no corresponding row."""


def at(seq, index, record):
    if not 1 <= index <= len(seq):
        raise InvalidReference(
            f"{record} aponta para o índice {index}, com {len(seq)} registros disponíveis."
        )
    return seq[index - 1]


class Records:
    def __init__(self, document, prefix):
        self.doc = document
        self.prefix = prefix

    def block(self, name):
        path = self.prefix + "/" + name
        if not self.doc.exists(path):
            raise ValueError("Registro ausente nesta versão do RTD: " + name)
        data = self.doc.openstream(path).read()
        if len(data) < 12:
            raise ValueError("Cabeçalho de registro incompleto: " + name)
        _, width, start, count = struct.unpack_from("<HHII", data)
        if (count and not width) or start + count * width > len(data):
            raise ValueError("Registro RTD inválido: " + name)
        return memoryview(data)[start : start + count * width], width, count

    def values(self, name, fmt):
        data, width, count = self.block(name)
        row = struct.Struct("<" + fmt)
        if count and width < row.size:
            raise ValueError("Formato de registro incompatível: " + name)
        return [row.unpack_from(data, i * width) for i in range(count)]

    def ids(self, name, fmt="i"):
        return [r[0] for r in self.values(name, fmt)]

    def optional_values(self, name, fmt):
        try:
            return self.values(name, fmt)
        except ValueError:
            return []

    def texts(self, name):
        raw, _, _ = self.block(name + "NAM")
        result = []
        for _, start, size, _ in self.values(name + "ATR", "4i"):
            if size and (start < 1 or start - 1 + size > len(raw)):
                raise ValueError("Índice textual RTD inválido.")
            result.append(
                bytes(raw[start - 1 : start - 1 + size])
                .decode("utf-16le")
                .rstrip("\x00")
            )
        return result


def outline_loops(code):
    """Read one outside loop (S) and every explicit hole (H) in a section."""
    if isinstance(code, SectionDrawing):
        if len(code.loops) != 1:
            raise ValueError("Perfil composto sem correspondência automática.")
        return code.loops
    if code.count("(S(") != 1:
        raise ValueError("Perfil composto ou sem contorno externo reconhecido.")
    loops = re.findall(r"\(([SH])\(((?:\([LA] [^()]*\))+)\)", code)
    kinds = ["S"] + ["H"] * code.count("(H(")
    if [kind for kind, _ in loops] != kinds:
        raise ValueError("Contorno de perfil não reconhecido.")
    return [_loop_parts(raw) for _, raw in loops]


def outline_parts(code):
    loops = outline_loops(code)
    if len(loops) > 1:
        raise ValueError("Perfil vazado sem correspondência automática.")
    return loops[0]


def _loop_parts(loop):
    parts = []
    points = []
    for op, raw in re.findall(r"\(([LA]) ([^()]*)\)", loop):
        numbers = tuple(map(float, raw.split()))
        if len(numbers) != (2 if op == "L" else 5) or not all(
            map(math.isfinite, numbers)
        ):
            raise ValueError("Parâmetros de perfil inválidos.")
        if op == "A":
            x, y, radius, start, sweep = numbers
            if radius < 0 or abs(sweep) > math.tau + 1e-6:
                raise ValueError("Arco inválido no contorno.")
            if radius >= 1e-9:
                # Match the vertex tolerance used when writing IFC curves.
                if min(2 * radius * abs(math.sin(sweep / d)) for d in (2, 4)) < 2e-8:
                    raise ValueError("Arco degenerado no contorno.")
                points.extend(
                    (x + radius * math.cos(t), y + radius * math.sin(t))
                    for t in (start, start + sweep / 2, start + sweep)
                )
            else:
                points.append((x, y))
        else:
            points.append(numbers)
        parts.append((op, numbers))
    if len(parts) < 3:
        raise ValueError("Perfil sem contorno fechado reconhecido.")
    x, y = points[0]
    dx, dy = max(((u - x, v - y) for u, v in points), key=lambda p: math.hypot(*p))
    if not any(abs(dx * (v - y) - dy * (u - x)) > 2e-8 * math.hypot(dx, dy)
               for u, v in points):
        raise ValueError("Contorno de perfil sem área.")
    return parts


def selected_elements(selection, dense, groups, sparse, member):
    """Decode the dense and sparse inverted bitmaps used by RV6 OEATR."""
    mode, start, count, _ = selection
    words = dense if mode == 2 else sparse
    if mode not in (2, 4) or start < 1 or count < 1 or start + count - 1 > len(words):
        raise ValueError(f"Lista de elementos inválida na barra {member}.")
    if mode == 2:
        blocks = range(1, count + 1)
    else:
        if start + count - 1 > len(groups):
            raise ValueError(f"Lista de elementos inválida na barra {member}.")
        blocks = groups[start - 1 : start - 1 + count]
    for group, mask in zip(blocks, words[start - 1 : start - 1 + count], strict=True):
        if group < 1:
            raise ValueError(f"Lista de elementos inválida na barra {member}.")
        for bit in range(32):
            if not (mask & (1 << bit)):
                yield 32 * (group - 1) + bit + 1


def design_labels(records, labels, size):
    """Optional design groups refer to object slots, not visible bar numbers."""
    result = {}
    try:
        selections = records.values("RdmObATR", "4i")
        keys = records.ids("RdmDtREC.LBL")
        dense = records.ids("RdmObREC") if any(s[0] == 2 for s in selections) else []
        groups, sparse = [], []
        if any(s[0] == 4 for s in selections):
            groups = records.ids("RdmObTYP")
            sparse = records.ids("RdmObDAT")
        for key, selection in zip(keys, selections, strict=True):
            if key <= 0 or not selection[2]:
                continue
            label = at(labels, key, "Lnm")
            for slot in selected_elements(selection, dense, groups, sparse, 0):
                if slot <= size:
                    result[slot] = label
    except ValueError:
        # Older or unconfigured projects may lack design labels. The member
        # geometry and connectivity are still validated by the main reader.
        return {}
    return result


def parse_rtd(data, *, excluded=None):
    """Return validated members and warnings, optionally recording every exclusion."""
    if excluded is None:
        excluded = {}
    warnings = []
    metadata = {}
    recovered = set()
    drawn = Counter()
    area_differences = {}
    with olefile.OleFileIO(io.BytesIO(data)) as doc:
        r, lib = Records(doc, "RV6STR"), Records(doc, "RV6STR.003")
        labels, links = lib.texts("Lnm"), lib.ids("LBREC")
        sec_names = r.ids("SBREC.LBL")
        mat_names = r.ids("MAREC.LBL") if doc.exists("RV6STR/MAREC.LBL") else []
        sec_info, lib_sections = r.values("SBREC", "4i"), lib.values("SBREC", "4i")
        # Shape IDs address the section catalogue. Its optional contour table
        # may stop before the last shape, or be absent for parametric sections.
        has_text = all(doc.exists("RV6STR.003/" + key) for key in ("SOATR", "SONAM"))
        contours = lib.texts("SO") if has_text else []
        dimensions = lib.optional_values("SRDIM", "33d")
        flags = lib.optional_values("SBFLG", "3h")
        mechanics = lib.optional_values("SBMEC", "16d")
        node_nums, coords = r.ids("NDNUM"), r.values("NDCOR", "3d")
        ends, sections = r.values("ELDAT", "2i"), r.ids("ELA01")
        gammas = r.ids("ELANG", "d") if doc.exists("RV6STR/ELANG") else []
        default_angles = []

        @lru_cache(maxsize=1)
        def drawings():
            return (
                lib.values("SHRC1", "iHH"),
                lib.values("SHDIM", "2id"),
                lib.values("SHRC2", "2di"),
                lib.ids("SBANG", "d"),
            )

        @lru_cache(maxsize=512)
        def read_drawing(shape_id, dim_id):
            # SHRC1 indexes SHDIM independently of both SO and SRDIM.
            try:
                refs, sizes, points, angles = drawings()
                drawing, count, extra = at(refs, shape_id, "SHRC1")
                start, size, scale = at(sizes, drawing, "SHDIM")
                if (count != 1 or extra or start < 1 or size < 1
                        or start - 1 + size > len(points)):
                    raise ValueError("Referência de desenho SH inválida.")
                angle = at(angles, shape_id, "SBANG")
                if not math.isfinite(angle):
                    raise ValueError("Ângulo da seção inválido.")
                rows = points[start - 1 : start - 1 + size]
                kind = at(flags, shape_id, "SBFLG")[2]
                dim = at(dimensions, dim_id, "SRDIM")
                return drawing_profile(rows, scale, kind, dim), angle, ""
            except ValueError as exc:
                # Keep this member's axis for the wireframe and report why
                # its solid could not be verified, without shifting indices.
                return "", 0.0, str(exc)

        def assignments(record):
            if not doc.exists("RV6STR/" + record):
                return {}
            result = {}
            for row, active, label in zip(
                r.values(record, "2i"),
                r.ids(record + ".RUI"),
                r.ids(record + ".LBL"),
                strict=True,
            ):
                if row[0] > 0 and active and label > 0:
                    result[row[0]] = label
            return result

        supports, releases = assignments("SUREC"), assignments("RLREC")
        definitions = lib.optional_values("RLREC", "2i") if releases else []
        masks = lib.optional_values("RLFLG", "H") if releases else []
        selections = r.values("OFDAT/OEATR", "4i")
        # RV6 omits unused bitmap tables. Read each format once, on the first
        # active bar that references it. Inactive slots may contain stale modes.
        dense = bins = masks_by_bin = None
        members, omitted = [], Counter()
        found = set()
        numbers = r.ids("OFDAT/OBNUM")
        design = design_labels(r, labels, len(numbers))
        objects = zip(
            numbers,
            r.ids("OFDAT/OBNUM.RUI"),
            r.ids("OFDAT/OBTYP", "h"),
            strict=True,
        )
        parents = r.ids("OFDAT/OBA06")

        def read_member(slot, num):
            nonlocal dense, bins, masks_by_bin
            idx = at(parents, slot, "OBA06")
            # A type-7 object can exist without an analytical element. Zero
            # means no parent, never the last ELDAT row or the visible number.
            if idx == 0 and (slot > len(selections) or selections[slot - 1] == (0, 0, 0, 0)):
                raise InvalidReference("Sem elemento associado (OBA06 = 0 e OEATR vazio).")
            selection = at(selections, slot, "OEATR")
            ni = at(ends, idx, "ELDAT")
            pts = tuple(at(coords, n, "NDCOR") for n in ni)
            ids = tuple(at(node_nums, n, "NDNUM") for n in ni)
            # RV6 can omit trailing angle records. Never shift a stored angle
            # to another member or replace an invalid numeric value.
            if idx > len(gammas):
                gamma = 0.0
            else:
                gamma = at(gammas, idx, "ELANG")
            if (
                not all(math.isfinite(t) for p in pts for t in p)
                or not math.isfinite(gamma)
                or math.dist(*pts) < 1e-8
            ):
                raise ValueError(f"Geometria inválida na barra {num}.")
            si = at(sections, idx, "ELA01")
            # The parent member may include intermediate analytical subdivisions.
            # A curved or multi-section axis cannot be represented by one prism.
            if selection[0] == 2 and dense is None:
                dense = r.ids("OFDAT/OEREC")
            elif selection[0] == 4 and bins is None:
                bins = r.ids("OFDAT/OETYP")
                masks_by_bin = r.ids("OFDAT/OEDAT")
            a, b = np.array(pts)
            vec = b - a
            valid_parent = False
            for fe in selected_elements(selection, dense, bins, masks_by_bin, num):
                valid_parent |= fe == idx
                if at(sections, fe, "ELA01") != si:
                    raise ValueError(
                        f"Seção variável na barra {num}. Exporte esta estrutura em IFC na origem."
                    )
                for ni_fe in at(ends, fe, "ELDAT"):
                    delta = np.asarray(at(coords, ni_fe, "NDCOR")) - a
                    distance = np.linalg.norm(
                        delta - np.clip(delta @ vec / (vec @ vec), 0, 1) * vec
                    )
                    if not math.isfinite(distance) or distance > 1e-5:
                        raise ValueError(f"Eixo curvo ou poligonal na barra {num}.")
            if not valid_parent:
                raise ValueError(f"Elemento principal não confirmado na barra {num}.")
            label = at(sec_names, si, "SBREC.LBL")
            section = at(labels, label, "Lnm (seção)")
            shape_id, _, dim_id, _ = at(
                lib_sections, at(links, label, "LBREC"), "SBREC da biblioteca"
            )
            dims, params = (), ()
            dim = dimensions[dim_id - 1] if 1 <= dim_id <= len(dimensions) else ()
            if dim and all(math.isfinite(d) and d > 0 for d in dim[14:18]):
                dims = dim[14:18]
            shape = contours[shape_id - 1].strip() if 1 <= shape_id <= len(contours) else ""
            profile_error = ""
            if not shape and 1 <= shape_id <= min(len(flags), len(mechanics)):
                params = parametric_profile(flags[shape_id - 1], mechanics[shape_id - 1], dim) or ()
                if params:
                    recovered.add(section)
                    if params[0] == "IfcIShapeProfileDef":
                        b, h, tw, tf = params[1]
                        dims = h, b, tw, tf
            if (not shape and not params and 1 <= shape_id <= len(flags)
                    and flags[shape_id - 1] in DRAWING_TYPES):
                shape, section_angle, profile_error = read_drawing(shape_id, dim_id)
                if shape:
                    drawn[section] += 1
                    gamma += section_angle
                    if math.isfinite(dim[1]) and dim[1] > 0:
                        difference = shape.area / dim[1] - 1
                        if abs(difference) > 0.01:
                            area_differences[section] = difference

            # A stale annotation does not invalidate a checked axis or section.
            material, release, freedoms = "", "", ("", "")
            try:
                mat = at(sec_info, si, "SBREC")[3]
                if mat > 0:
                    material = at(labels, at(mat_names, mat, "MAREC.LBL"), "Lnm (material)")
            except InvalidReference as exc:
                metadata.setdefault("material", []).append((num, str(exc)))
            support = []
            for n in ni:
                try:
                    support.append(at(labels, supports[n], "Lnm (apoio)") if n in supports else "")
                except InvalidReference as exc:
                    metadata.setdefault("apoio", []).append((num, str(exc)))
                    support.append("")
            if idx in releases:
                key = releases[idx]
                try:
                    release = at(labels, key, "Lnm (liberação)")
                    mi = at(definitions, at(links, key, "LBREC"), "RLREC")[1]
                    if mi > 0:
                        (mask,) = at(masks, mi, "RLFLG")
                        freedoms = tuple(
                            ", ".join(
                                name
                                for bit, name in enumerate(("UX", "UY", "UZ", "RX", "RY", "RZ"))
                                if mask & (1 << (end * 6 + bit))
                            )
                            for end in (0, 1)
                        )
                except InvalidReference as exc:
                    metadata.setdefault("liberação", []).append((num, str(exc)))
            if idx > len(gammas):
                default_angles.append(num)
            return Member(
                num, ids, pts, section, material, shape, gamma, tuple(support),
                release, freedoms, section_dims=dims,
                design_label=design.get(slot, ""), ifc_profile=params,
                profile_error=profile_error,
            )

        for slot, (num, active, kind) in enumerate(objects, start=1):
            if not num or not active:
                continue
            if kind != 7:
                omitted[kind] += 1
                continue
            if num in found:
                raise ValueError(f"Numeração de barra repetida: {num}")
            found.add(num)
            try:
                members.append(read_member(slot, num))
            except InvalidReference as exc:
                excluded[num] = str(exc)

        if excluded:
            first = next(iter(excluded))
            detail = f"Barra {first} — {excluded[first]}"
            if not members:
                raise ValueError("Nenhuma barra com referências válidas. " + detail)
            listed = ", ".join(map(str, list(excluded)[:20]))
            if len(excluded) > 20:
                listed += ", …"
            warnings.append(
                f"Conversão parcial. {len(members)} de {len(found)} barras lidas. "
                f"Barras omitidas ({len(excluded)}): {listed}. {detail}"
            )
        if not members:
            raise ValueError("O RTD não contém barras RV6 compatíveis.")
        for field, problems in metadata.items():
            first, reason = problems[0]
            warnings.append(
                f"Dados incompletos de {field}. Barras afetadas: {len({n for n, _ in problems})}. "
                f"Barra {first} — {reason} Confira no Robot."
            )
        if recovered:
            warnings.append(
                "Perfis sem contorno reconstruídos pelas dimensões e pela área do RTD: "
                + ", ".join(sorted(recovered))
            )
        if drawn:
            count = sum(drawn.values())
            warnings.append(
                f"O app usou desenhos internos do RTD em {count} "
                f"{'barra' if count == 1 else 'barras'} de {len(drawn)} "
                f"{'seção' if len(drawn) == 1 else 'seções'}. "
                "Confira os perfis e a orientação no Robot."
            )
        for name, difference in area_differences.items():
            percent = f"{abs(difference):.2%}".replace(".", ",")
            direction = "menor" if difference < 0 else "maior"
            warnings.append(
                f"{name} ({drawn[name]} {'barra' if drawn[name] == 1 else 'barras'}) · "
                f"A área do desenho é {percent} {direction} que a área de catálogo do RTD. "
                "Confira antes de quantificar."
            )
        if default_angles:
            if len(default_angles) == 1:
                affected = f"na barra {default_angles[0]}"
            else:
                listed = ", ".join(map(str, default_angles[:20]))
                if len(default_angles) > 20:
                    listed += ", …"
                affected = f"em {len(default_angles)} barras ({listed})"
            warnings.append(
                f"Ângulo gama ausente {affected}. O app adotou 0°. "
                "Confira a orientação da seção no Robot."
            )
        if omitted:
            warnings.append(
                f"{sum(omitted.values())} objetos RTD de outros tipos ficaram fora da conversão de barras."
            )
        return members, warnings
