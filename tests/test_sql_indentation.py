import pytest
from streamlit.testing.v1 import AppTest
from pathlib import Path

from sql_indentation import debug_sql, format_indentation


def test_debug_distinguishes_syntax_from_layout():
    errors = debug_sql("SELECT a FROM (")
    assert any(d["Jenis"] == "Error sintaks" and d["Baris"] == 1 and d["Kolom"] == 15 for d in errors)
    assert debug_sql("SELECT 1;\n") == []
    layout = debug_sql("select a,b from src")
    assert layout and all(d["Jenis"] == "Saran format" for d in layout)


def test_debug_ui_invalid_then_corrected_input():
    app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "app.py")).run(timeout=20)
    app.text_area(key="indent_source").set_value("SELECT a FROM (")
    app.button(key="indent_run").click().run(timeout=20)
    assert not app.exception
    assert any("error sintaks" in e.value for e in app.error)
    assert any(d["Kode"] == "PRS" for d in app.session_state["indent_debug"][1])
    app.text_area(key="indent_source").set_value("SELECT 1;\n").run()
    assert not app.error
    app.button(key="indent_debug_run").click().run(timeout=20)
    assert not app.exception
    assert any("Tidak ada error sintaks" in s.value for s in app.success)


@pytest.mark.parametrize("spaces", [2, 4])
def test_layout_preserves_literals_comments_and_statements(spaces):
    source = "select a, 'a  b' as label from src; -- keep this\nselect c, d from other;"
    result = format_indentation(source, spaces=spaces)
    assert "\n" + " " * spaces + "a," in result
    assert "'a  b'" in result
    assert "-- keep this" in result
    assert result.count(";") == 2
    assert "select" in result
    assert format_indentation(result, spaces=spaces) == result


def test_invalid_and_empty_input():
    assert format_indentation("  ") == ""
    with pytest.raises(ValueError, match="sintaks"):
        format_indentation("SELECT a FROM (")


def test_format_ui_and_stale_result():
    app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "app.py")).run(timeout=20)
    app.text_area(key="indent_source").set_value("select a, b from src")
    app.button(key="indent_run").click().run(timeout=20)
    assert not app.exception
    assert "\n    a," in app.session_state["indent_result"][1]
    app.selectbox(key="indent_spaces").set_value(2).run()
    assert any("pengaturan berubah" in info.value for info in app.info)
    app.button(key="indent_run").click().run(timeout=20)
    assert "\n  a," in app.session_state["indent_result"][1]
    app.button(key="indent_clear").click().run()
    assert app.text_area(key="indent_source").value == ""
    assert not app.exception
