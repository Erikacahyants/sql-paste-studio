import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from script_analyzer import analyze_script, load_operations


def step(result, operation):
    return next(s for s in result["steps"] if s["operation"] == operation)


def names(items):
    return [i["name"] for i in items]


@pytest.mark.parametrize("dialect", ["hive", "impala", "spark", "ansi"])
def test_insert_source_target_filter(dialect):
    result = analyze_script("INSERT INTO prd.target\nSELECT * FROM raw.source\nWHERE date_process='2026-11-12';", dialect)
    item = step(result, "INSERT INTO")
    assert names(item["sources"]) == ["raw.source"]
    assert names(item["targets"]) == ["prd.target"]
    assert item["effect"] == "append"
    assert item["lines"] == {"start": 1, "end": 3}
    assert "2026-11-12" in result["summary"]
    assert len(result["graph"]["edges"]) == 2
    json.dumps(result)


def test_hive_overwrite_partition_join_cast_group():
    result = analyze_script("""INSERT OVERWRITE TABLE dest PARTITION (dt='2026-11-12')
SELECT a.id, CAST(SUM(a.amount) AS DECIMAL(18,2))
FROM src a JOIN lookup b ON a.id=b.id
WHERE a.amount>0 GROUP BY a.id;""")
    item = step(result, "INSERT OVERWRITE")
    assert set(names(item["sources"])) == {"src", "lookup"}
    assert names(item["targets"]) == ["dest"]
    assert item["effect"] == "overwrite"
    assert {"PARTITION", "CAST", "GROUP BY", "WHERE", "JOIN"} <= {t["operation"] for t in item["transformations"]}


def test_cte_subqueries_union_and_self_insert():
    result = analyze_script("WITH c AS (SELECT * FROM raw.a) INSERT INTO dest SELECT * FROM c UNION ALL SELECT * FROM dest")
    item = step(result, "INSERT INTO")
    assert set(names(item["sources"])) == {"raw.a", "dest"}
    assert names(item["targets"]) == ["dest"]


def test_view_is_metadata_not_copy():
    result = analyze_script("CREATE VIEW db.v AS SELECT * FROM (SELECT * FROM db.src) s")
    item = step(result, "CREATE VIEW")
    assert item["effect"] == "metadata"
    assert names(item["sources"]) == ["db.src"]
    assert item["targets"][0]["kind"] == "view"


@pytest.mark.parametrize("sql,operation,effect", [
    ("UPDATE dest SET value=1 WHERE id=2", "UPDATE", "update"),
    ("DELETE FROM dest WHERE id=2", "DELETE", "delete"),
    ("DROP TABLE dest", "DROP", "delete"),
    ("TRUNCATE TABLE dest", "TRUNCATE", "delete"),
    ("CREATE TABLE dest (id INT)", "CREATE", "create"),
])
def test_sql_mutations(sql, operation, effect):
    item = step(analyze_script(sql, "impala"), operation)
    assert names(item["targets"]) == ["dest"]
    assert item["effect"] == effect


def test_sql_file_locations():
    item = step(analyze_script("LOAD DATA INPATH '/incoming/a' OVERWRITE INTO TABLE dest"), "LOAD DATA")
    assert names(item["sources"]) == ["/incoming/a"]
    assert item["effect"] == "overwrite"
    item = step(analyze_script("INSERT OVERWRITE DIRECTORY '/out' SELECT * FROM src"), "INSERT OVERWRITE")
    assert names(item["targets"]) == ["/out"]
    item = step(analyze_script("CREATE EXTERNAL TABLE dest (id INT) LOCATION '/data'"), "CREATE")
    assert names(item["locations"]) == ["/data"]


def test_spark_file_source():
    item = step(analyze_script("CREATE TABLE dest AS SELECT * FROM parquet.`/data/input`", "spark"), "CREATE")
    assert names(item["sources"]) == ["/data/input"]
    assert item["sources"][0]["kind"] == "path"


def test_semicolons_comments_and_original_lines():
    src = "-- DROP TABLE fake;\nSELECT ';' AS x FROM actual;\n\nINSERT INTO target SELECT * FROM other;"
    r = analyze_script(src)
    assert len(r["steps"]) == 2
    assert names(r["steps"][0]["sources"]) == ["actual"]
    assert r["steps"][1]["lines"] == {"start": 4, "end": 4}


def test_embedded_sql_static_variable_and_runtime_parameter():
    src = '''#!/bin/bash
DB=warehouse
D="$1"
hive -e "INSERT INTO ${DB}.dest SELECT * FROM raw.src WHERE dt='$D';"
'''
    r = analyze_script(src)
    item = step(r, "INSERT INTO")
    assert r["input_type"] == "Shell Script dengan embedded SQL"
    assert names(item["targets"]) == ["warehouse.dest"]
    assert item["certainty"] == "uncertain"
    assert any(p["name"] == "$1" for p in r["parameters"])
    assert item["lines"] == {"start": 4, "end": 4}


@pytest.mark.parametrize("marker,resolved", [("EOF", "warehouse.dest"), ("'EOF'", "${DB}.dest")])
def test_heredoc_quote_semantics(marker, resolved):
    src = f'''#!/bin/bash
DB=warehouse
beeline <<{marker}
INSERT INTO ${{DB}}.dest
SELECT * FROM raw.src;
EOF
'''
    r = analyze_script(src)
    item = step(r, "INSERT INTO")
    assert names(item["targets"]) == [resolved]
    assert item["lines"] == {"start": 4, "end": 5}


def test_single_quoted_sql_does_not_expand_shell_variables():
    r = analyze_script("DB=warehouse\nhive -e 'SELECT * FROM ${DB}.src'")
    assert names(step(r, "SELECT")["sources"]) == ["${DB}.src"]
    assert r["uncertainties"]


def test_conditional_assignment_does_not_leak():
    r = analyze_script('''DB=old
if [ "$1" = yes ]; then
 DB=new
fi
hive -e "INSERT INTO ${DB}.dest SELECT * FROM src"
''')
    assert names(step(r, "INSERT INTO")["targets"]) == ["${DB}.dest"]
    assert r["uncertainties"]


def test_shell_loops_dependencies_spark_and_hdfs():
    r = analyze_script('''#!/bin/bash
BASE=/warehouse
hadoop fs -put /tmp/a "${BASE}/incoming"
hdfs dfs -rm -r -skipTrash "${BASE}/old"
for f in /tmp/*.csv; do
 hdfs dfs -put "$f" "${BASE}/incoming"
done
bash ./next.sh "$1"
spark-submit --master yarn job.py
''')
    put = step(r, "hdfs dfs -put")
    assert names(put["sources"]) == ["/tmp/a"]
    assert names(put["targets"]) == ["/warehouse/incoming"]
    delete = step(r, "hdfs dfs -rm")
    assert delete["effect"] == "delete"
    assert names(delete["targets"]) == ["/warehouse/old"]
    assert {"./next.sh", "job.py"} <= set(names(r["dependencies"]))
    assert any(s["context"] for s in r["steps"] if s["operation"] == "hdfs dfs -put")


def test_missing_sql_file_is_not_read(tmp_path):
    path = tmp_path / "external.sql"
    path.write_text("DROP TABLE secret")
    r = analyze_script(f'hive -f "{path.as_posix()}"')
    assert not any(s["operation"] == "DROP" for s in r["steps"])
    assert path.as_posix() in names(r["dependencies"])


def test_no_execution_of_substitution_or_shell(tmp_path):
    sentinel = tmp_path / "executed"
    r = analyze_script(f'#!/bin/bash\nX=$(touch "{sentinel.as_posix()}")\nrm -rf /not-real\n')
    assert not sentinel.exists()
    assert r["uncertainties"]
    assert step(r, "rm")["effect"] == "delete"


def test_dynamic_sql_and_invalid_sql_are_not_claimed_as_known():
    for src in ["EXECUTE IMMEDIATE sql_variable", "INSERT INTO", "SELECT * FROM ${DB}.src"]:
        r = analyze_script(src)
        assert r["uncertainties"]
        assert any(s["certainty"] == "uncertain" for s in r["steps"])


def test_custom_dictionary_without_parser_change():
    ops = load_operations()
    ops["archive-file"] = {"description": "Mengarsipkan file", "effect": "move", "paths": "transfer"}
    r = analyze_script("archive-file /tmp/a /archive/a", input_type="shell", operations=ops)
    item = step(r, "archive-file")
    assert names(item["sources"]) == ["/tmp/a"]
    assert names(item["targets"]) == ["/archive/a"]
    assert item["description"].startswith("Mengarsipkan file")


def test_non_sql_heredoc_does_not_fabricate_sql():
    r = analyze_script("cat <<EOF\nDROP TABLE fake;\nEOF\n", input_type="shell")
    assert not any(s["operation"] == "DROP" for s in r["steps"])
    assert r["uncertainties"]


def test_source_mutation_invalidates_static_variables():
    r = analyze_script('DB=old\nsource env.sh\nhive -e "SELECT * FROM $DB.src"')
    assert names(step(r, "SELECT")["sources"]) == ["$DB.src"]


def test_limits_and_json_contract():
    with pytest.raises(ValueError):
        analyze_script("x" * 200001)
    r = analyze_script("SELECT * FROM src;\nDELETE FROM dest;")
    assert json.loads(json.dumps(r)) == r
    for s in r["steps"]:
        assert 1 <= s["lines"]["start"] <= s["lines"]["end"] <= 2


def test_unused_cte_not_in_lineage_and_scalar_subquery_is_included():
    r = analyze_script("WITH unused AS (SELECT * FROM secret) SELECT (SELECT MAX(id) FROM lookups) FROM actual")
    assert set(names(step(r, "SELECT")["sources"])) == {"actual", "lookups"}
    r = analyze_script("WITH unused AS (SELECT * FROM secret) SELECT 1")
    assert not step(r, "SELECT")["sources"]


def test_known_tables_remain_known_with_dynamic_filter():
    r = analyze_script("INSERT INTO dest SELECT * FROM src WHERE dt='${DATE}'")
    item = step(r, "INSERT INTO")
    assert item["certainty"] == "uncertain"
    assert item["sources"][0]["certainty"] == "detected"
    assert item["targets"][0]["certainty"] == "detected"


def test_bound_sql_parameter_is_uncertain():
    r = analyze_script("SELECT * FROM src WHERE dt=:date_process", dialect="ansi")
    assert step(r, "SELECT")["certainty"] == "uncertain"
    assert r["uncertainties"]


def test_equals_option_and_hdfs_threads():
    r = analyze_script('hive --execute="SELECT * FROM src"\nhdfs dfs -put -t 4 /in /out')
    assert names(step(r, "SELECT")["sources"]) == ["src"]
    assert names(step(r, "hdfs dfs -put")["sources"]) == ["/in"]


def test_redirection_effect_and_destination():
    r = analyze_script("cat /in > /out", input_type="shell")
    item = step(r, "redirect")
    assert names(item["targets"]) == ["/out"]
    assert item["effect"] == "overwrite"


def test_multiline_variable_not_inventing_original_line_numbers():
    r = analyze_script('''Q="SELECT *
FROM src"
hive -e "$Q"
''')
    assert r["uncertainties"]
    assert all(1 <= s["lines"]["start"] <= s["lines"]["end"] <= 4 for s in r["steps"])
