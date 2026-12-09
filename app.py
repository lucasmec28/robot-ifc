import hashlib
from pathlib import Path

import streamlit as st

from demo import example
from exchange import export_ifc
from robot import parse_rtd
from scene import extract, html_view, read_ifc
from wireframe import from_ifc, from_robot, write_dxf

st.set_page_config(
    page_title="Robot IFC · LRO", layout="wide", initial_sidebar_state="collapsed"
)
st.title("Robot IFC")
st.caption(
    "Conversão de modelos do Robot em IFC, exportação de unifilar DXF 3D e inspeção de estruturas."
)
upload = st.file_uploader(
    "Abrir modelo RTD ou IFC",
    type=["rtd", "ifc"],
    help="Até 80 MB. Sem arquivo, o visualizador mostra um pórtico de demonstração.",
)
data = upload.getvalue() if upload else None
title = Path(upload.name).stem if upload else "Pórtico de demonstração"
ext = Path(upload.name).suffix.lower() if upload else ""
model_key = hashlib.sha256(data).hexdigest() if data is not None else "demo"
key = (title, ext, model_key)
if data is not None and len(data) > 80 * 1024**2:
    st.error("Arquivo maior que 80 MB. Exporte um subconjunto do modelo.")
    st.stop()
if st.session_state.get("wireframe_export_key") != key:
    try:
        with st.spinner("Preparando o modelo 3D…"):
            notes = []
            downloads = {}
            if ext == ".rtd":
                members, notes = parse_rtd(data)
                try:
                    model = export_ifc(members, title, model_key)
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
                            f"DXF {kind} · {len(frame.axes)} barras · {count} linhas 3D · metros"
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
                        export_ifc(members, title, model_key, "IFC2X3")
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
with st.container(horizontal=True):
    for schema, data_out in downloads.items():
        filename = title + ("_IFC2x3.ifc" if schema == "IFC2x3" else ".ifc")
        st.download_button(
            f"Baixar {schema}",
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
