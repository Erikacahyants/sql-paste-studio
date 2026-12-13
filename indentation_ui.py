"""Streamlit interface for standalone SQL indentation."""
import streamlit as st

from sql_indentation import debug_sql, format_indentation


SAMPLE = """WITH ringkasan AS (SELECT kode_cabang, SUM(saldo) AS total FROM transaksi GROUP BY kode_cabang)
SELECT r.kode_cabang, r.total, CASE WHEN r.total > 1000000 THEN 'Besar' ELSE 'Kecil' END AS kategori
FROM ringkasan r WHERE r.total > 0 ORDER BY r.total DESC;"""


def render_indentation() -> None:
    st.subheader("Rapikan indentasi SQL")
    st.caption("Rapikan spasi, baris, dan indentasi SQL. Query hanya diolah sebagai teks.")
    left, right = st.columns(2, gap="large")
    with left, st.container(border=True):
        example, clear = st.columns(2)
        if example.button("Isi contoh", key="indent_example", use_container_width=True):
            st.session_state["indent_source"] = SAMPLE
        if clear.button("Bersihkan", key="indent_clear", use_container_width=True):
            st.session_state["indent_source"] = ""
            st.session_state.pop("indent_result", None)
            st.session_state.pop("indent_debug", None)
        source = st.text_area("SQL yang ingin dirapikan", key="indent_source", height=360)
        dialects = {"Hive": "hive", "Impala": "impala", "Spark": "sparksql", "SQL umum": "ansi"}
        dialect = dialects[st.selectbox("Dialek SQL", list(dialects), key="indent_dialect")]
        spaces = st.selectbox("Spasi per tingkat indentasi", [4, 2], key="indent_spaces")
        signature = (source, dialect, spaces)
        run_format = st.button("Rapikan indentasi", key="indent_run", type="primary")
        run_debug = st.button("Debug SQL", key="indent_debug_run")
        if run_format or run_debug:
            st.session_state.pop("indent_result", None)
            st.session_state.pop("indent_debug", None)
            if source.strip():
                try:
                    with st.spinner("Memeriksa SQL..."):
                        diagnostics = debug_sql(source, dialect, spaces)
                        st.session_state["indent_debug"] = (signature, diagnostics)
                        if run_format and not any(d["Jenis"] == "Error sintaks" for d in diagnostics):
                            output = format_indentation(source, dialect, spaces)
                            st.session_state["indent_result"] = (signature, output)
                except ValueError as exc:
                    st.error(str(exc))
            else:
                st.info("Paste SQL terlebih dahulu.")
    with right, st.container(border=True):
        st.markdown("**Debug SQL**")
        st.caption("Pemeriksaan sintaks dan format pada input asli. Tidak terhubung ke database; nama tabel/kolom, hasil query, dan error saat eksekusi belum diverifikasi.")
        debug_result = st.session_state.get("indent_debug")
        if debug_result and debug_result[0] == signature:
            diagnostics = debug_result[1]
            errors = sum(d["Jenis"] == "Error sintaks" for d in diagnostics)
            if errors:
                st.error(f"Ditemukan {errors} error sintaks. Perbaiki input lalu periksa ulang.")
            else:
                st.success("Tidak ada error sintaks yang terdeteksi untuk dialek ini.")
            if diagnostics:
                st.dataframe(diagnostics, hide_index=True, use_container_width=True)
                with st.expander("Input dengan nomor baris", expanded=bool(errors)):
                    st.code("\n".join(f"{i:4} | {line}" for i, line in enumerate(source.splitlines(), 1)), language=None)
        elif debug_result:
            st.info("Input atau pengaturan berubah. Klik Debug SQL untuk memperbarui pemeriksaan.")
        else:
            st.info("Klik Debug SQL atau Rapikan indentasi untuk memeriksa input.")
        st.markdown("**Hasil indentasi**")
        result = st.session_state.get("indent_result")
        if result and result[0] == signature:
            st.code(result[1], language="sql", wrap_lines=False)
            st.download_button("Download SQL", result[1], file_name="formatted_query.sql", mime="text/plain")
            st.caption("Salin lewat ikon di pojok kanan atas blok SQL.")
        elif result:
            st.info("Input atau pengaturan berubah. Klik Rapikan indentasi untuk memperbarui hasil.")
        else:
            st.info("Paste SQL, pilih ukuran indentasi, lalu klik Rapikan indentasi.")
