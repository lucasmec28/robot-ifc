"""Read straight Robot RV6 members and their section and restraint labels."""

import io
import math
import re
import struct
from collections import Counter
from dataclasses import dataclass

import numpy as np
import olefile


@dataclass
class Member:
    number: int
    nodes: tuple
    ends: tuple
    section: str
    material: str
    outline: str
    gamma: float = 0.0
    supports: tuple = ("", "")
    release: str = ""
    freedoms: tuple = ("", "")
    # Optional RV6 section dimensions (h, b, tw, tf in metres) and design label.
    section_dims: tuple = ()
    design_label: str = ""


def at(seq, index):
    if not 1 <= index <= len(seq):
        raise ValueError("O RTD contém uma referência fora dos registros disponíveis.")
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


def outline_parts(code):
    if code.count("(S(") != 1:
        raise ValueError("Perfil composto, vazado ou sem contorno simples reconhecido.")
    match = re.search(r"\(S\(((?:\([LA] [^()]*\))+)\)", code)
    if not match:
        raise ValueError("Contorno de perfil não reconhecido.")
    parts = []
    for op, raw in re.findall(r"\(([LA]) ([^()]*)\)", match[1]):
        numbers = tuple(map(float, raw.split()))
        if len(numbers) != (2 if op == "L" else 5) or not all(
            map(math.isfinite, numbers)
        ):
            raise ValueError("Parâmetros de perfil inválidos.")
        parts.append((op, numbers))
    if len(parts) < 3:
        raise ValueError("Perfil sem contorno fechado reconhecido.")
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
            label = at(labels, key)
            for slot in selected_elements(selection, dense, groups, sparse, 0):
                if slot <= size:
                    result[slot] = label
    except ValueError:
        # Older or unconfigured projects may lack design labels. The member
        # geometry and connectivity are still validated by the main reader.
        return {}
    return result


def parse_rtd(data):
    with olefile.OleFileIO(io.BytesIO(data)) as doc:
        r, lib = Records(doc, "RV6STR"), Records(doc, "RV6STR.003")
        labels, links = lib.texts("Lnm"), lib.ids("LBREC")
        sec_names, mat_names = r.ids("SBREC.LBL"), r.ids("MAREC.LBL")
        sec_info, lib_sections = r.values("SBREC", "4i"), lib.values("SBREC", "4i")
        try:
            dimensions = lib.values("SRDIM", "33d")
        except ValueError:
            dimensions = []
        contours = lib.texts("SO")
        node_nums, coords = r.ids("NDNUM"), r.values("NDCOR", "3d")
        ends, sections = r.values("ELDAT", "2i"), r.ids("ELA01")
        gammas = r.ids("ELANG", "d") if doc.exists("RV6STR/ELANG") else []
        default_angles = []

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
        definitions = lib.values("RLREC", "2i") if releases else []
        masks = lib.ids("RLFLG", "H") if releases else []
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
            r.ids("OFDAT/OBA06"),
            strict=True,
        )
        for slot, (num, active, kind, idx) in enumerate(objects, start=1):
            if not num or not active:
                continue
            if kind != 7:
                omitted[kind] += 1
                continue
            if num in found:
                raise ValueError(f"Numeração de barra repetida: {num}")
            found.add(num)
            ni = at(ends, idx)
            pts = tuple(at(coords, n) for n in ni)
            ids = tuple(at(node_nums, n) for n in ni)
            # RV6 can omit trailing angle records. Never shift a stored angle
            # to another member or replace an invalid numeric value.
            if idx > len(gammas):
                gamma = 0.0
                default_angles.append(num)
            else:
                gamma = at(gammas, idx)
            if (
                not all(math.isfinite(t) for p in pts for t in p)
                or not math.isfinite(gamma)
                or math.dist(*pts) < 1e-8
            ):
                raise ValueError(f"Geometria inválida na barra {num}.")
            si = at(sections, idx)
            # The parent member may include intermediate analytical subdivisions.
            # A curved or multi-section axis cannot be represented by one prism.
            selection = at(selections, slot)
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
                if at(sections, fe) != si:
                    raise ValueError(
                        f"Seção variável na barra {num}. Exporte esta estrutura em IFC na origem."
                    )
                for ni_fe in at(ends, fe):
                    delta = np.asarray(at(coords, ni_fe)) - a
                    distance = np.linalg.norm(
                        delta - np.clip(delta @ vec / (vec @ vec), 0, 1) * vec
                    )
                    if distance > 1e-5:
                        raise ValueError(f"Eixo curvo ou poligonal na barra {num}.")
            if not valid_parent:
                raise ValueError(f"Elemento principal não confirmado na barra {num}.")
            label = at(sec_names, si)
            shape_id, _, dim_id, _ = at(lib_sections, at(links, label))
            shape = at(contours, shape_id)
            dims = ()
            if 1 <= dim_id <= len(dimensions):
                candidate = at(dimensions, dim_id)[14:18]
                if all(math.isfinite(d) and d > 0 for d in candidate):
                    dims = candidate
            mat = at(sec_info, si)[3]
            material = at(labels, at(mat_names, mat)) if mat > 0 else ""
            support = tuple(
                at(labels, supports[n]) if n in supports else "" for n in ni
            )
            release, freedoms = "", ("", "")
            if idx in releases:
                key = releases[idx]
                release = at(labels, key)
                mi = at(definitions, at(links, key))[1]
                if mi > 0:
                    mask = at(masks, mi)
                    freedoms = tuple(
                        ", ".join(
                            name
                            for bit, name in enumerate(
                                ("UX", "UY", "UZ", "RX", "RY", "RZ")
                            )
                            if mask & (1 << (end * 6 + bit))
                        )
                        for end in (0, 1)
                    )
            members.append(
                Member(
                    num,
                    ids,
                    pts,
                    at(labels, label),
                    material,
                    shape,
                    gamma,
                    support,
                    release,
                    freedoms,
                    section_dims=dims,
                    design_label=design.get(slot, ""),
                )
            )
        if not members:
            raise ValueError("O RTD não contém barras RV6 compatíveis.")
        warnings = []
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
