import hashlib
from pathlib import Path

import streamlit as st

from demo import example
from exchange import export_ifc
from robot import parse_rtd
from scene import extract, html_view, read_ifc

st.set_page_config(
    page_title="Robot IFC · LRO", layout="wide", initial_sidebar_state="collapsed"
)
st.title("Robot IFC")
st.caption("Conversão de barras do Robot em IFC4 ou IFC2x3 e inspeção de modelos 3D.")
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
if st.session_state.get("dual_export_key") != key:
    try:
        with st.spinner("Preparando o modelo 3D…"):
            notes = []
            downloads = {}
            if ext == ".rtd":
                members, notes = parse_rtd(data)
                model = export_ifc(members, title, model_key)
            elif ext == ".ifc":
                model = read_ifc(data)
            else:
                model = example()
            scene = extract(model, title)
            if scene["skipped"]:
                notes.append(
                    f"{len(scene['skipped'])} elementos com representação ficaram fora da vista. IDs STEP: "
                    + ", ".join(map(str, scene["skipped"][:30]))
                )
            if ext != ".ifc":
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
            result = (html_view(scene), downloads, notes)
            st.session_state.update(dual_export_key=key, result=result)
    except Exception as e:
        st.error(f"Não foi possível abrir o modelo. {str(e)[:380]}")
        st.stop()
html, downloads, notes = st.session_state.result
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
    st.download_button(
        "Baixar visualizador offline",
        html,
        title + "_3D.html",
        "text/html",
        on_click="ignore",
    )
st.iframe(html, height=800, alt="Visualizador estrutural 3D")
