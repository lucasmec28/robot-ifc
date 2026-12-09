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
st.caption("Conversão de barras do Robot em IFC4 e inspeção de modelos 3D.")
upload = st.file_uploader(
    "Abrir modelo RTD ou IFC",
    type=["rtd", "ifc"],
    help="Até 80 MB. Sem arquivo, o visualizador mostra um pórtico de demonstração.",
)
data = upload.getvalue() if upload else None
title = Path(upload.name).stem if upload else "Pórtico de demonstração"
ext = Path(upload.name).suffix.lower() if upload else ""
key = (title, ext, hashlib.sha256(data).hexdigest() if data is not None else "demo")
if data is not None and len(data) > 80 * 1024**2:
    st.error("Arquivo maior que 80 MB. Exporte um subconjunto do modelo.")
    st.stop()
if st.session_state.get("model_key") != key:
    try:
        with st.spinner("Preparando o modelo 3D…"):
            notes = []
            if ext == ".rtd":
                members, notes = parse_rtd(data)
                model = export_ifc(members, title, key[-1])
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
            result = (
                html_view(scene),
                (model.to_string().encode("utf-8") if ext != ".ifc" else None),
                notes,
            )
            st.session_state.update(model_key=key, result=result)
    except Exception as e:
        st.error(f"Não foi possível abrir o modelo. {str(e)[:380]}")
        st.stop()
html, ifc, notes = st.session_state.result
for msg in notes:
    st.warning(msg)
buttons = st.columns([1, 1, 3])
if ifc:
    buttons[0].download_button(
        "Baixar IFC4", ifc, title + ".ifc", "application/octet-stream"
    )
buttons[1].download_button(
    "Baixar visualizador offline", html, title + "_3D.html", "text/html"
)
st.iframe(html, height=800, alt="Visualizador estrutural 3D")
