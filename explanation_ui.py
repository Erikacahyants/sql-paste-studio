"""Streamlit presentation of the analyzer's structured JSON."""
from __future__ import annotations

import html
import json

import graphviz
import streamlit as st

from script_analyzer import MAX_INPUT, analyze_script

SAMPLE = '''#!/bin/bash
DB=prd_sri_datalake
TANGGAL="$1"
hdfs dfs -put /tmp/input.csv /data/incoming/input.csv
hive -e "INSERT OVERWRITE TABLE ${DB}.target_table
PARTITION (date_process='${TANGGAL}')
SELECT CAST(saldo AS DECIMAL(18,2)) AS saldo
FROM prd_txf_datalake.source_table
WHERE date_process='${TANGGAL}';"
'''


def _ref(item):
    lines = item["lines"]
    return f'[baris {lines["start"]}–{lines["end"]}](#explain-line-{lines["start"]})'


def _plain(value):
    # Source identifiers/expressions are untrusted Markdown too.
    return html.escape(str(value)).replace("[", "&#91;").replace("]", "&#93;").replace("*", "&#42;").replace("_", "&#95;").replace("`", "&#96;")


def render_explanation():
    st.subheader("Penjelasan SQL / Shell Script")
    st.caption("Analisis statis lokal tanpa AI, koneksi database, atau eksekusi script. Input diproses di server aplikasi; jalankan aplikasi di komputer sendiri untuk pemrosesan lokal.")
    source_mode = st.radio("Sumber kode", ["Paste", "Buka file"], horizontal=True, key="explain_source_mode")
    if source_mode == "Buka file":
        upload = st.file_uploader("File SQL / Shell Script (UTF-8)", type=["sql", "sh", "bash", "hql", "txt"], key="explain_upload")
        source = ""
        if upload:
            if upload.size > MAX_INPUT * 4:
                st.error("File terlalu besar. Maksimal 200.000 karakter.")
                return
            try:
                source = upload.getvalue().decode("utf-8-sig")
            except UnicodeDecodeError:
                st.error("File harus memakai encoding UTF-8.")
                return
    else:
        if st.button("Isi contoh SQL dalam Shell", key="explain_example"):
            st.session_state["explain_source"] = SAMPLE
        source = st.text_area("SQL / Shell Script yang dianalisis", key="explain_source", height=300)
    left, right = st.columns(2)
    dialect = left.selectbox("Dialek SQL", ["hive", "impala", "spark", "ansi"], key="explain_dialect")
    kind = right.selectbox("Jenis input", ["auto", "sql", "shell"], format_func=lambda x: {"auto": "Deteksi otomatis", "sql": "SQL", "shell": "Shell Script"}[x], key="explain_kind")
    signature = (source, dialect, kind)
    if st.button("Analisis script", type="primary", disabled=not source.strip(), key="explain_run"):
        try:
            with st.spinner("Menganalisis struktur script…"):
                result = analyze_script(source, dialect, kind)
            st.session_state["explain_result"] = (signature, result)
        except ValueError as exc:
            st.error(str(exc))
            return
    saved = st.session_state.get("explain_result")
    if not saved or saved[0] != signature:
        st.info("Klik Analisis script untuk menampilkan hasil input saat ini.")
        return
    result = saved[1]
    st.caption(f"Jenis terdeteksi: {result['input_type']} · Dialek: {dialect}")
    st.markdown("### Ringkasan fungsi script")
    st.write(result["summary"])
    if result["uncertainties"]:
        with st.expander(f"Tidak dapat dipastikan — {len(result['uncertainties'])} catatan", expanded=True):
            for item in result["uncertainties"]:
                st.markdown(f"- {_plain(item['description'])} — {_ref(item)}")
    st.markdown("### Source dan target")
    found = False
    for step in result["steps"]:
        for role, title in (("sources", "Source"), ("targets", "Target"), ("locations", "Lokasi objek"), ("references", "Referensi (peran belum pasti)")):
            for item in step.get(role, []):
                found = True
                status = "Terdeteksi" if item["certainty"] == "detected" else "Tidak dapat dipastikan"
                st.markdown(f"- **{title}** ({item['kind']}): {_plain(item['name'])} · {status} — {_ref(item)}")
    if not found:
        st.info("Tidak ada source/target yang dapat ditetapkan dari input ini.")
    st.markdown("### Alur data")
    if result["graph"]["nodes"]:
        graph = graphviz.Digraph(graph_attr={"rankdir": "LR"})
        for node in result["graph"]["nodes"]:
            graph.node(node["id"], label=graphviz.escape(node["label"]), shape="box" if node["kind"] == "operation" else "ellipse")
        for edge in result["graph"]["edges"]:
            graph.edge(edge["source"], edge["target"], style="solid" if edge["certainty"] == "detected" else "dashed")
        st.graphviz_chart(graph, use_container_width=True)
        st.caption("Panah menunjukkan source → operasi → target. Garis putus-putus berarti nilai atau jalur eksekusi belum pasti; grafik bukan bukti bahwa proses berhasil dijalankan.")
    else:
        st.caption("Belum ada hubungan data yang dapat divisualisasikan.")
    st.markdown("### Tahapan proses dan detail command")
    st.caption("Urutan mengikuti kode sumber. Cabang, fungsi, loop, dan pipeline tidak dianggap pasti dijalankan berurutan. Referensi menunjuk rentang statement/blok asli.")
    for index, step in enumerate(result["steps"], 1):
        status = "Terdeteksi" if step["certainty"] == "detected" else "Tidak dapat dipastikan"
        st.markdown(f"**{index}. {_plain(step['operation'])}** · {status} — {_ref(step)}")
        st.write(step["description"])
        with st.expander(f"Detail command {index}"):
            if step["context"]:
                st.write("Konteks bersyarat / runtime: " + "; ".join(step["context"]))
            st.caption(f"Parser: {step['parser']} · Efek: {step['effect']}")
            st.code(step["code"], language="sql" if step["parser"] in {"sqlglot", "sqlfluff"} else "bash")
            if step.get("resolved_command"):
                st.caption("Resolusi statis (bukan hasil eksekusi)")
                st.code(step["resolved_command"], language="bash")
    st.markdown("### Transformasi data")
    transforms = [t for s in result["steps"] for t in s["transformations"]]
    for item in transforms:
        st.markdown(f"- **{item['operation']}**: {_plain(item['description'])} — {_ref(item)}")
        st.code(item["expression"], language="sql")
    if not transforms:
        st.caption("Tidak ada transformasi SQL yang teridentifikasi.")
    st.markdown("### Operasi yang mengubah atau menghapus data")
    changes = [s for s in result["steps"] if s["effect"] not in {"read", "transform", "parameter", "control", "delegate"}]
    for item in changes:
        st.markdown(f"- **{_plain(item['operation'])}** ({item['effect']}): {_plain(item['description'])} — {_ref(item)}")
    if not changes:
        st.caption("Tidak terdeteksi operasi perubahan data.")
    st.markdown("### Parameter dan dependencies")
    for item in result["parameters"]:
        st.markdown(f"- {_plain(item['name'])} = {_plain(item['value'])} — {_ref(item)}")
    for item in result["dependencies"]:
        st.markdown(f"- Dependency ({item['kind']}): {_plain(item['name'])} — {_ref(item)}")
    if not result["parameters"] and not result["dependencies"]:
        st.caption("Tidak ada parameter atau dependency shell yang teridentifikasi.")
    st.download_button("Download analisis JSON", data=json.dumps(result, ensure_ascii=False, indent=2), file_name="script_analysis.json", mime="application/json", key="explain_download")
    st.markdown("### Kode asli — referensi baris")
    # Keep anchors outside an expander so every finding can navigate immediately.
    rows = "".join(f'<div id="explain-line-{i}" style="scroll-margin-top:80px"><span style="color:#737373;display:inline-block;min-width:4em">{i}</span>{html.escape(line) or " "}</div>' for i, line in enumerate(source.splitlines(), 1))
    st.markdown('<style>[id^="explain-line-"]:target{background:#fff1a8;color:#111}</style>'
                '<pre style="overflow-x:auto;padding:1rem;border:1px solid #ddd">' + rows + '</pre>', unsafe_allow_html=True)
