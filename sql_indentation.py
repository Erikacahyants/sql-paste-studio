"""SQL layout formatting without executing queries."""
from sqlfluff.core import FluffConfig, Linter


def _config(source: str, dialect: str, spaces: int) -> FluffConfig:
    if len(source) > 100_000:
        raise ValueError("Input maksimal 100.000 karakter.")
    if dialect not in {"hive", "impala", "sparksql", "ansi"} or spaces not in {2, 4}:
        raise ValueError("Pilih dialek dan ukuran indentasi yang tersedia.")
    return FluffConfig(
        configs={"indentation": {"indent_unit": "space", "tab_space_size": spaces}},
        overrides={
            "dialect": dialect, "templater": "raw",
            "rules": "LT01,LT02,LT03,LT04,LT07,LT08,LT09,LT10,LT11,LT12,LT13,LT14",
        },
        ignore_local_config=True,
    )


def debug_sql(source: str, dialect: str = "hive", spaces: int = 4) -> list[dict]:
    """Report syntax and layout diagnostics against the original input."""
    config = _config(source, dialect, spaces)
    if not source.strip():
        return []
    result = Linter(config=config).lint_string(source, fix=False)
    diagnostics = []
    for violation in result.get_violations():
        code = violation.rule_code()
        syntax = code in {"PRS", "LXR", "TMP"}
        diagnostics.append({
            "Jenis": "Error sintaks" if syntax else "Saran format",
            "Baris": violation.line_no,
            "Kolom": violation.line_pos,
            "Kode": code,
            "Detail": violation.desc(),
            "Saran": (
                "Periksa sintaks di sekitar posisi ini dan kecocokan dialek SQL."
                if syntax else "Klik Rapikan indentasi untuk menerapkan perbaikan format."
            ),
        })
    return diagnostics


def format_indentation(source: str, dialect: str = "hive", spaces: int = 4) -> str:
    if not source.strip():
        return ""
    result = Linter(config=_config(source, dialect, spaces)).lint_string(source, fix=True)
    errors = [v for v in result.get_violations() if v.rule_code() in {"PRS", "LXR", "TMP"}]
    if errors:
        first = errors[0]
        raise ValueError(
            f"SQL belum bisa dirapikan pada baris {first.line_no}. "
            "Periksa sintaks atau pilih dialek yang sesuai."
        )
    return result.fix_string()[0]
