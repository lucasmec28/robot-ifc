import hashlib
import io
import os
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

import streamlit as st

from demo import example
from exchange import export_ifc, split_ifc_members
from revit import export_revit
from robot import parse_rtd
from scene import extract, html_view, read_ifc
from wireframe import from_ifc, from_robot, write_dxf


def quantity(n, noun):
    return f"{n} {noun}" + ("" if n == 1 else "s")


def plugin_zip():
    # Build from the add-in folder only. Never bundle uploaded projects, tests
    # or Autodesk reference binaries.
    folder = Path(__file__).with_name("revit2024")
    if not (folder / "Instalar.cmd").is_file():
        return None
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(folder.iterdir()):
            if not path.is_file() or path.is_symlink():
                continue
            if path.suffix.lower() in {".cs", ".cmd", ".ps1", ".md"} or path.name == "RobotBarras.dll":
                archive.write(path, path.name)
    return buffer.getvalue()


def revit_downloads(members, title, model_key):
    st.caption(
        "O app lê o RTD e gera um arquivo de intercâmbio .r24. "
        "O plugin cria as peças no Revit 2024 com as famílias da sua biblioteca, sem ligações."
    )
    content = None
    if members:
        prefix = st.text_input(
            "Prefixo das famílias no Revit (opcional)",
            value=os.getenv("ROBOT_FAMILY_PREFIX", ""),
            placeholder="Ex. EMP-",
            max_chars=100,
            help="O plugin filtra os nomes das famílias por este início. Deixe vazio para consultar todas.",
        )
        try:
            content = export_revit(members, title, model_key, prefix)
        except (ValueError, TypeError, ArithmeticError) as e:
            st.warning(f"Não foi possível gerar o arquivo .r24. {str(e)[:260]}")
    else:
        st.info("Abra um arquivo .rtd para conferir as seções e baixar as barras.")

    with st.container(horizontal=True):
        if content:
            st.download_button(
                "Baixar barras .r24", content, title + ".r24",
                "application/octet-stream", type="primary", on_click="ignore",
            )
        plugin = plugin_zip()
        if plugin:
            st.download_button(
                "Baixar plugin Revit 2024", plugin, "RobotBarras-Revit2024.zip",
                "application/zip", on_click="ignore",
            )
    st.caption(
        "Extraia o ZIP e execute Instalar.cmd com o Revit fechado. Abra um projeto vazio ou um modelo "
        "com as famílias carregadas. Em Complementos → Ferramentas externas → Robot - Importar "
        "barras, selecione o .r24. Use os tipos do projeto ou escolha outro RVT 2024 como biblioteca. Confira as sugestões e salve como .rvt."
    )
    if not content:
        return
    roles = {"column": "Pilar", "beam": "Viga", "brace": "Contraventamento"}
    profiles = ET.fromstring(content).findall("Profiles/Profile")
    rows, warnings = [], {}
    for profile in profiles:
        p = profile.attrib
        count = int(p["count"])
        if p["warning"]:
            group = p["name"], p["warning"]
            warnings[group] = warnings.get(group, 0) + count
        rows.append({
            "Seção no Robot": p["name"], "Função": roles[p["role"]],
            "Barras": count, "Forma": p["shape"],
            "Altura (mm)": float(p["h"]), "Largura (mm)": float(p["b"]),
            "Alma (mm)": float(p["tw"]), "Mesa (mm)": float(p["tf"]),
        })
    for (name, message), count in warnings.items():
        st.warning(f"{name} · {quantity(count, 'barra')} · {message}")
    st.caption(
        f"{quantity(len(members), 'barra')} em {quantity(len(rows), 'grupo')}. "
        "O plugin compara as dimensões "
        "com as famílias disponíveis e pede revisão quando há dúvidas."
    )
    st.dataframe(rows, hide_index=True, width="stretch")


st.set_page_config(
    page_title="Robot IFC · LRO", layout="wide", initial_sidebar_state="collapsed"
)
st.title("Robot IFC")
st.caption(
    "Barras do Robot para Revit 2024, conversão em IFC, unifilar DXF 3D e inspeção de estruturas."
)
upload_limit_mb = st.get_option("server.maxUploadSize")
upload = st.file_uploader(
    "Abrir modelo RTD ou IFC",
    type=["rtd", "ifc"],
    help=(
        f"Até {upload_limit_mb} MB. Para barras RV6 sem contorno textual, "
        "o app procura o desenho do perfil no próprio RTD. "
        "Sem arquivo, o visualizador mostra um pórtico de demonstração."
    ),
)
# Match the decimal MB shown by the Streamlit file uploader.
if upload is not None and upload.size > upload_limit_mb * 1_000_000:
    st.error(f"Arquivo maior que {upload_limit_mb} MB. Exporte um subconjunto do modelo.")
    st.stop()

if upload is None:
    with st.expander("Corrigir um DXF anterior"):
        st.iframe(
            Path(__file__).with_name("reparar_dxf.html").read_text(encoding="utf-8"),
            height="content",
            alt="Correção local das camadas de um unifilar DXF do Robot IFC",
        )

data = upload.getvalue() if upload else None
title = Path(upload.name).stem if upload else "Pórtico de demonstração"
ext = Path(upload.name).suffix.lower() if upload else ""
model_key = hashlib.sha256(data).hexdigest() if data is not None else "demo"
key = (title, ext, model_key)

# Render Revit independently, even if IFC generation or tessellation fails.
members, ifc_members = [], []
partial_ifc = False
if ext == ".rtd":
    try:
        reader_key = ("rv6-sh", model_key)
        if st.session_state.get("rtd_key") != reader_key:
            omitted = {}
            bars, messages = parse_rtd(data, excluded=omitted)
            st.session_state.pop("wireframe_export_key", None)
            st.session_state.update(
                rtd_key=reader_key, rtd_bars=bars, rtd_notes=messages, rtd_omitted=omitted
            )
        members = st.session_state.rtd_bars
        for msg in st.session_state.rtd_notes:
            st.warning(msg)
        omitted = st.session_state.rtd_omitted
        if omitted:
            with st.expander("Barras omitidas de todas as exportações"):
                st.text("\n".join(f"{num} · {reason}" for num, reason in omitted.items()))
        ifc_members, no_solid = split_ifc_members(members)
        partial_ifc = bool(omitted or no_solid)
        if no_solid:
            st.warning(
                f"Barras sem sólido IFC · {len(no_solid)} de {len(members)}. "
                "Os eixos continuam disponíveis no DXF."
            )
            with st.expander("Barras sem sólido IFC"):
                st.text("\n".join(f"{num} · {reason}" for num, reason in no_solid.items()))
    except Exception as e:
        st.error(f"Não foi possível abrir o modelo. {str(e)[:380]}")
        st.stop()
else:
    for field in ("rtd_key", "rtd_bars", "rtd_notes", "rtd_omitted"):
        st.session_state.pop(field, None)
with st.expander("Revit 2024", expanded=bool(members)):
    revit_downloads(members, title, model_key)
if st.session_state.get("wireframe_export_key") != key:
    try:
        with st.spinner("Preparando o modelo 3D…"):
            notes = []
            downloads = {}
            if ext == ".rtd":
                try:
                    model = export_ifc(ifc_members, title, model_key) if ifc_members else None
                except (ValueError, TypeError, RuntimeError) as e:
                    model = None
                    notes.append(
                        f"Sólidos IFC indisponíveis para este RTD. {str(e)[:260]}"
                    )
            elif ext == ".ifc":
                model = read_ifc(data)
            else:
                model = example()
            html = None
            if model is not None:
                try:
                    scene = extract(model, title)
                    html = html_view(scene)
                    if scene["skipped"]:
                        notes.append(
                            f"{len(scene['skipped'])} elementos ficaram fora da vista 3D. IDs STEP: "
                            + ", ".join(map(str, scene["skipped"][:30]))
                        )
                except (ValueError, RuntimeError, TypeError, AttributeError) as e:
                    notes.append(f"Vista de sólidos indisponível. {str(e)[:260]}")

            dxf_files = []
            dxf_notes = []
            excluded = []
            try:
                models = (
                    {"Robot": from_robot(members)} if ext == ".rtd" else from_ifc(model)
                )
                if not models:
                    notes.append(
                        "DXF indisponível. O modelo não contém barras estruturais reconhecidas."
                    )
                for kind, frame in models.items():
                    suffix = (
                        ("_" + {"físico": "fisico", "analítico": "analitico"}[kind])
                        if len(models) > 1
                        else ""
                    )
                    label = "Baixar unifilar DXF" + (f" ({kind})" if suffix else "")
                    if frame.axes:
                        dxf_files.append(
                            (
                                label,
                                title + "_unifilar" + suffix + ".dxf",
                                write_dxf(frame.axes),
                            )
                        )
                        count = sum(len(a.segments) for a in frame.axes)
                        dxf_notes.append(
                            f"DXF {kind} · {quantity(len(frame.axes), 'barra')} · "
                            f"{quantity(count, 'linha')} 3D · metros"
                        )
                    if frame.inferred:
                        notes.append(
                            f"{frame.inferred} barras do DXF usam o eixo geométrico entre os centroides das seções extrudadas. Confira excentricidades e encontros antes de usar no cálculo."
                        )
                    if frame.skipped:
                        notes.append(
                            f"{len(frame.skipped)} barras ficaram fora do DXF {kind}."
                        )
                        excluded.extend(f"{kind} · {row}" for row in frame.skipped)
            except (
                ValueError,
                RuntimeError,
                TypeError,
                AttributeError,
                ArithmeticError,
            ) as e:
                notes.append(f"Falha ao gerar o unifilar DXF. {str(e)[:260]}")
            if ext != ".ifc" and model is not None:
                downloads["IFC4"] = model.to_string().encode("utf-8")
                try:
                    model_2x3 = (
                        export_ifc(ifc_members, title, model_key, "IFC2X3")
                        if ext == ".rtd"
                        else example("IFC2X3")
                    )
                    downloads["IFC2x3"] = model_2x3.to_string().encode("utf-8")
                except (ValueError, TypeError, RuntimeError) as e:
                    notes.append(
                        f"Exportação IFC2x3 indisponível para este modelo. {str(e)[:260]}"
                    )
            result = (html, downloads, notes, dxf_files, dxf_notes, excluded)
            st.session_state.update(wireframe_export_key=key, result=result)
    except Exception as e:
        st.error(f"Não foi possível abrir o modelo. {str(e)[:380]}")
        st.stop()
html, downloads, notes, dxf_files, dxf_notes, excluded = st.session_state.result
for msg in notes:
    st.warning(msg)
if partial_ifc and downloads:
    st.warning(
        f"IFC parcial com {quantity(len(ifc_members), 'barra')}. Confira as omissões acima."
    )
with st.container(horizontal=True):
    for schema, data_out in downloads.items():
        suffix = "_parcial" if partial_ifc else ""
        filename = title + suffix + ("_IFC2x3.ifc" if schema == "IFC2x3" else ".ifc")
        st.download_button(
            f"Baixar {schema}" + (" (parcial)" if partial_ifc else ""),
            data_out,
            filename,
            "application/octet-stream",
            on_click="ignore",
        )
    for label, filename, content in dxf_files:
        st.download_button(
            label, content, filename, "application/dxf", on_click="ignore"
        )
    if html:
        st.download_button(
            "Baixar visualizador offline",
            html,
            title + "_3D.html",
            "text/html",
            on_click="ignore",
        )
for summary in dxf_notes:
    st.caption(summary)
if excluded:
    with st.expander("Barras omitidas do DXF"):
        st.text("\n".join(excluded))
if html:
    st.iframe(html, height=800, alt="Visualizador estrutural 3D")
