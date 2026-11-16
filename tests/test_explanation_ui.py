from pathlib import Path

from streamlit.testing.v1 import AppTest


def test_explanation_end_to_end_and_stale_input():
    app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "app.py")).run(timeout=20)
    assert not app.exception
    assert "Penjelasan SQL / Shell Script" in [t.label for t in app.tabs]
    app.text_area(key="explain_source").set_value("INSERT INTO target SELECT * FROM source WHERE dt='2026-11-12'")
    app.button(key="explain_run").click().run(timeout=20)
    assert not app.exception
    result = app.session_state["explain_result"][1]
    assert result["steps"][0]["targets"][0]["name"] == "target"
    assert any("#explain-line-1" in m.value for m in app.markdown)
    app.text_area(key="explain_source").set_value("SELECT 1").run()
    assert any("input saat ini" in i.value for i in app.info)
    assert not any("#explain-line-1" in m.value for m in app.markdown)


def test_embedded_example_and_escaped_source_display():
    app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "app.py")).run(timeout=20)
    app.button(key="explain_example").click().run()
    app.button(key="explain_run").click().run(timeout=20)
    assert not app.exception
    assert app.session_state["explain_result"][1]["input_type"] == "Shell Script dengan embedded SQL"
    app.text_area(key="explain_source").set_value("SELECT '<script>alert(1)</script>' FROM src")
    app.button(key="explain_run").click().run(timeout=20)
    assert not app.exception
    code_display = next(m.value for m in app.markdown if '<pre style=' in m.value)
    assert "&lt;script&gt;" in code_display
    assert "<script>" not in code_display
