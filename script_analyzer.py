"""Local, non-executing SQL/Bash analysis. Public output is JSON-serializable.

No subprocess, database connection, shell evaluation, or user-path reads belong here.
Line ranges refer to the original input (1-based, inclusive). A statement range is
used when an AST node has no precise location. Findings describe intent, not success.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import sqlglot
from sqlglot import exp
from sqlglot.optimizer.scope import Scope, build_scope
from tree_sitter import Language, Parser
import tree_sitter_bash

MAX_INPUT = 200_000
VAR = re.compile(r"\$\{([^}]+)\}|\$([A-Za-z_][A-Za-z0-9_]*|[0-9]+|[@*?#$!\-])")
SQL_CLIENTS = {"hive", "beeline", "impala-shell", "spark-sql"}
CONTROL = {"if_statement", "for_statement", "while_statement", "case_statement", "c_style_for_statement"}


def load_operations(path: str | Path | None = None) -> dict:
    """Trusted application configuration only; never a path extracted from input."""
    return json.loads(Path(path or Path(__file__).with_name("operation_dictionary.json")).read_text(encoding="utf-8"))


def _walk(node):
    yield node
    for child in node.named_children:
        yield from _walk(child)


def _text(node):
    return node.text.decode("utf-8")


def _resolve(value: str, variables: dict) -> str:
    # One expansion pass: Bash does not recursively evaluate expanded values.
    # Keep multiline variable values unresolved so original SQL line offsets stay valid.
    def replace(match):
        replacement = variables.get(match.group(1) or match.group(2), match.group(0))
        return replacement if "\n" not in replacement else match.group(0)
    return VAR.sub(replace, value)


def _dynamic(value: str) -> bool:
    return bool(VAR.search(value) or "$(" in value or "`" in value or "<(" in value or ">(" in value)


def _shell_value(node, variables):
    """Conservative quote-aware expansion, without executing substitutions."""
    raw = _text(node)
    if node.type == "raw_string":
        return raw[1:-1]
    if node.type == "string":
        raw = raw[1:-1]
    if node.type == "concatenation":
        return "".join(_shell_value(c, variables) for c in node.named_children)
    # Preserve escaped dollars, which must not expand.
    raw = raw.replace(r"\$", "\x00DOLLAR\x00")
    return _resolve(raw, variables).replace("\x00DOLLAR\x00", "$")


class Analyzer:
    def __init__(self, source, dialect, operations):
        self.source = source
        self.dialect = dialect
        self.operations = operations
        self.result = {"version": 1, "input_type": "SQL", "dialect": dialect,
                       "summary": "", "steps": [], "parameters": [], "dependencies": [],
                       "uncertainties": [], "graph": {"nodes": [], "edges": []}}

    def add(self, operation, start, end, code, *, sources=None, targets=None,
            certainty="detected", context=None, parser=None, description=None):
        info = self.operations.get(operation, {"description": "Operasi belum dikenali", "effect": "unknown"})
        item = {"id": f"step-{len(self.result['steps']) + 1}", "operation": operation,
                "description": description or info["description"], "effect": info.get("effect", "unknown"),
                "lines": {"start": start, "end": end}, "code": code,
                "certainty": certainty, "context": context or [], "parser": parser,
                "sources": sources or [], "targets": targets or [], "transformations": []}
        self.result["steps"].append(item)
        return item

    def uncertain(self, message, start, end):
        self.result["uncertainties"].append({"description": "Tidak dapat dipastikan: " + message,
                                             "lines": {"start": start, "end": end}})

    def resource(self, name, kind, start, end, certainty="detected"):
        return {"name": name, "kind": kind, "certainty": certainty,
                "lines": {"start": start, "end": end}}

    def sql(self, source, base=1, context=None):
        """Tokenize first so semicolons in strings/comments do not split statements."""
        read = {"impala": "hive", "ansi": None}.get(self.dialect, self.dialect)
        try:
            tokens = sqlglot.tokenize(source, read=read)
        except sqlglot.errors.SqlglotError:
            self.fallback(source, base, base + source.count("\n"), context)
            return
        start = 0
        for stop in [t.end + 1 for t in tokens if t.token_type.name == "SEMICOLON"] + [len(source)]:
            raw = source[start:stop]
            if raw.strip():
                # Include comment lines in the enclosing statement range.
                offset = len(raw) - len(raw.lstrip())
                line = base + source[:start + offset].count("\n")
                end = base + source[:stop].rstrip().count("\n")
                self.sql_statement(raw.strip(), line, end, read, context)
            start = stop

    def sql_statement(self, raw, start, end, read, context):
        dynamic = bool(VAR.search(raw) or re.search(r"\bEXECUTE\b|\bPREPARE\b", raw, re.I))
        placeholders = {}

        def placeholder(match):
            key = f"UNRESOLVED_VALUE_{len(placeholders)}"
            placeholders[key] = match.group(0)
            return key

        parsed_raw = VAR.sub(placeholder, raw)
        def original(value):
            for key, value_raw in placeholders.items():
                value = value.replace(key, value_raw)
            return value
        try:
            tree = sqlglot.parse_one(parsed_raw, read=read)
            if isinstance(tree, exp.Command):
                raise ValueError("unsupported command")
        except (sqlglot.errors.SqlglotError, ValueError):
            self.fallback(raw, start, end, context)
            return
        if tree is None:
            return
        dynamic = dynamic or any(isinstance(n, (exp.Placeholder, exp.Parameter)) for n in tree.walk())
        certainty = "uncertain" if dynamic else "detected"
        if dynamic:
            self.uncertain("SQL mengandung parameter atau konstruksi dinamis; nama/efek akhir bergantung pada runtime.", start, end)
        operation = tree.key.upper()
        if isinstance(tree, exp.Insert):
            operation = "INSERT OVERWRITE" if tree.args.get("overwrite") else "INSERT INTO"
        elif isinstance(tree, exp.Create):
            operation = "CREATE VIEW" if tree.args.get("kind") == "VIEW" else "CREATE"
        elif isinstance(tree, exp.LoadData):
            operation = "LOAD DATA"
        elif isinstance(tree, exp.TruncateTable):
            operation = "TRUNCATE"
        elif isinstance(tree, (exp.Select, exp.Union, exp.Intersect, exp.Except, exp.Subquery)):
            operation = "SELECT"

        sources, targets = [], []
        def table_resource(table, kind="table"):
            name = original(".".join(p.name for p in table.parts))
            resource_certainty = "uncertain" if VAR.search(name) else "detected"
            if table.db in {"parquet", "csv", "json", "orc", "delta"}:
                return self.resource(original(table.name), "path", start, end, resource_certainty)
            return self.resource(name, kind, start, end, resource_certainty)

        target_node = tree.this if isinstance(tree, (exp.Insert, exp.Create, exp.Update, exp.Delete, exp.Drop, exp.LoadData, exp.Alter)) else None
        if isinstance(target_node, exp.Schema):
            target_node = target_node.this
        if isinstance(target_node, exp.Table):
            targets.append(table_resource(target_node, "view" if tree.args.get("kind") == "VIEW" else "table"))
        elif isinstance(target_node, exp.Directory):
            targets.append(self.resource(original(target_node.this.this), "path", start, end, certainty))
        if isinstance(tree, exp.TruncateTable):
            targets.extend(table_resource(t) for t in tree.find_all(exp.Table))
        # Scope-aware resolution excludes CTE aliases, but retains physical tables
        # even when an unrelated CTE happens to have the same name.
        physical = []
        scope_root = None
        try:
            scope_root = build_scope(tree)
            visited = set()
            def collect(scope):
                if id(scope) in visited:
                    return
                visited.add(id(scope))
                for _, source in scope.selected_sources.values():
                    if isinstance(source, exp.Table):
                        physical.append(source)
                    elif isinstance(source, Scope):
                        collect(source)
                for child in scope.subquery_scopes + scope.union_scopes:
                    collect(child)
            if scope_root:
                collect(scope_root)
        except (sqlglot.errors.SqlglotError, ValueError):
            self.uncertain("lineage scope SQL tidak lengkap.", start, end)
        ctes = {cte.alias_or_name for cte in tree.find_all(exp.CTE)}
        if scope_root is None:
            physical = [t for t in tree.find_all(exp.Table)
                        if t is not target_node and (t.db or t.name not in ctes)
                        and operation not in {"DROP", "TRUNCATE"}]
        if isinstance(tree, (exp.Update, exp.Delete)) and isinstance(target_node, exp.Table):
            physical.append(target_node)
        for t in physical:
            r = table_resource(t)
            if r["name"] not in {x["name"] for x in sources}:
                sources.append(r)
        if isinstance(tree, exp.LoadData):
            sources.append(self.resource(original(tree.args["inpath"].this), "path", start, end, certainty))
        item = self.add(operation, start, end, raw, sources=sources, targets=targets,
                        certainty=certainty, context=context, parser="sqlglot")
        if tree.args.get("overwrite") and operation == "LOAD DATA":
            item["effect"] = "overwrite"
            item["description"] += "; OVERWRITE mengganti isi target/partisi"
        if isinstance(tree, exp.Create) and tree.args.get("replace"):
            item["effect"] = "replace"
            item["description"] += "; OR REPLACE mengganti objek yang sudah ada"
        for location in tree.find_all(exp.LocationProperty):
            item.setdefault("locations", []).append(self.resource(original(location.this.this), "path", start, end, certainty))
        classes = [(exp.Join, "JOIN"), (exp.Where, "WHERE"), (exp.Group, "GROUP BY"),
                   (exp.Having, "HAVING"), (exp.Cast, "CAST"), (exp.Partition, "PARTITION"),
                   (exp.Distinct, "DISTINCT"), (exp.Order, "ORDER BY"), (exp.Limit, "LIMIT"),
                   (exp.Union, "UNION"), (exp.Window, "WINDOW")]
        for cls, key in classes:
            for node in tree.find_all(cls):
                item["transformations"].append({"operation": key, "description": self.operations[key]["description"],
                    "expression": original(node.sql(dialect=read)), "lines": {"start": start, "end": end}, "certainty": certainty})
        for node in tree.find_all(exp.Func):
            if not isinstance(node, exp.Cast):
                item["transformations"].append({"operation": "FUNCTION", "description": self.operations["FUNCTION"]["description"],
                    "expression": original(node.sql(dialect=read)), "lines": {"start": start, "end": end}, "certainty": certainty})
        item["operations"] = list(dict.fromkeys([operation] + (["SELECT"] if tree.find(exp.Select) else [])
                                               + [t["operation"] for t in item["transformations"]]))
        if sources:
            item["description"] = "Mengambil data dari " + ", ".join(x["name"] for x in sources) + ". " + item["description"]
        if targets:
            item["description"] += ": " + ", ".join(x["name"] for x in targets)
        filters = [x["expression"] for x in item["transformations"] if x["operation"] == "WHERE"]
        if filters:
            item["description"] += ". Filter: " + "; ".join(filters)
        if context:
            item["description"] = "Jika blok terkait dijalankan: " + item["description"]
        if operation not in self.operations:
            item["certainty"] = "uncertain"
            self.uncertain(f"semantik operasi {operation} belum didukung.", start, end)

    def fallback(self, raw, start, end, context):
        # SQLFluff must use the RAW templater: never render Jinja/macros from input.
        from sqlfluff.core import Linter, FluffConfig
        dialect = {"spark": "sparksql", "ansi": "ansi"}.get(self.dialect, self.dialect)
        item = self.add("SQL belum didukung", start, end, raw, certainty="uncertain", context=context, parser="sqlfluff")
        try:
            config = FluffConfig(overrides={"dialect": dialect, "templater": "raw"})
            parsed = Linter(config=config).parse_string(raw)
            if parsed.tree and not parsed.violations and not list(parsed.tree.recursive_crawl("unparsable")):
                item["description"] = "Sintaks terbaca oleh SQLFluff; peran source/target dan efek belum dapat dipastikan"
                item["references"] = [self.resource(t.raw, "table_reference", start, end, "uncertain")
                                      for t in parsed.tree.recursive_crawl("table_reference")]
        except (ValueError, KeyError, sqlglot.errors.SqlglotError):
            pass
        self.uncertain("parser utama tidak mendukung statement ini. Tidak ada lineage yang diklaim untuk statement ini.", start, end)

    def shell(self):
        root = Parser(Language(tree_sitter_bash.language())).parse(self.source.encode("utf-8")).root_node
        if root.has_error:
            for node in _walk(root):
                if node.type == "ERROR" or node.is_missing:
                    self.uncertain("struktur Bash tidak lengkap atau tidak valid.", node.start_point.row + 1, node.end_point.row + 1)
        variables = {}

        def visit(node, context=None):
            context = context or []
            start, end = node.start_point.row + 1, node.end_point.row + 1
            raw = _text(node)
            if node.type in {"comment", "heredoc_body", "command_substitution", "process_substitution"}:
                return
            if node.type in CONTROL or node.type in {"function_definition", "subshell", "list", "pipeline"}:
                key = "if" if node.type == "if_statement" else "case" if node.type == "case_statement" else "loop" if node.type in {"for_statement", "while_statement", "c_style_for_statement"} else "control"
                label = f"{node.type}, baris {start}"
                self.add(key, start, end, raw, context=context, parser="tree-sitter-bash",
                         description=self.operations.get(key, {}).get("description", "Blok fungsi/subshell/pipeline atau kondisi &&/||; urutan runtime belum pasti"))
                saved = dict(variables)
                for child in node.named_children:
                    visit(child, context + [label])
                    # Never propagate assignments across branches or iterations.
                    variables.clear()
                    variables.update(saved)
                assigned = [c.child_by_field_name("name") for c in _walk(node) if c.type == "variable_assignment"]
                if node.type not in {"function_definition", "subshell", "pipeline"}:
                    for name in assigned:
                        if name:
                            variables.pop(_text(name), None)
                self.uncertain("cabang, pengulangan, fungsi, atau pipeline membutuhkan kondisi runtime; urutan di bawah adalah urutan kode.", start, end)
                return
            if node.type == "variable_assignment":
                name_node = node.child_by_field_name("name")
                value_node = node.child_by_field_name("value")
                if not name_node:
                    return
                name = _text(name_node)
                value = _shell_value(value_node, variables) if value_node else ""
                uncertain = bool(context) or _dynamic(value)
                if uncertain:
                    variables.pop(name, None)
                else:
                    variables[name] = value
                item = self.add("assignment", start, end, raw, certainty="uncertain" if uncertain else "detected", context=context, parser="tree-sitter-bash")
                item["description"] = f"Variabel {name} = {value}" + (" (Tidak dapat dipastikan saat runtime)" if uncertain else "")
                self.result["parameters"].append({"name": name, "value": value, "certainty": item["certainty"], "lines": item["lines"]})
                if uncertain:
                    self.uncertain(f"nilai variabel {name} bergantung pada runtime.", start, end)
                return
            if node.type == "command":
                self.shell_command(node, variables, context)
                return
            if node.type == "file_redirect":
                dest = node.child_by_field_name("destination")
                if dest:
                    value = _shell_value(dest, variables)
                    is_input = raw.lstrip().startswith("<")
                    item = self.add("redirect", start, end, raw, context=context,
                                    description="Membaca stdin dari file" if is_input else "Menambahkan stdout ke file" if raw.lstrip().startswith(">>") else "Mengarahkan keluaran ke file; isi file dapat tertimpa",
                                    parser="tree-sitter-bash", sources=[self.resource(value, "path", start, end)] if is_input else [],
                                    targets=[] if is_input else [self.resource(value, "path", start, end)])
                    item["effect"] = "read" if is_input else "append" if raw.lstrip().startswith(">>") else "overwrite"
                return
            for child in node.named_children:
                visit(child, context)

        visit(root)
        # Parameters are discovered from AST expansion nodes, not comments/SQL quotes.
        for node in _walk(root):
            if node.type in {"simple_expansion", "expansion"}:
                value = _text(node)
                if re.match(r"\$(?:[0-9@*?#$!\-]|\{[0-9@*?#$!\-])", value):
                    self.result["parameters"].append({"name": value, "value": "Tidak dapat dipastikan: parameter runtime",
                        "certainty": "uncertain", "lines": {"start": node.start_point.row + 1, "end": node.end_point.row + 1}})

    def shell_command(self, node, variables, context):
        start, end = node.start_point.row + 1, node.end_point.row + 1
        children = [c for c in node.named_children if c.type not in {"variable_assignment", "file_redirect", "heredoc_redirect"}]
        if not children:
            return
        # Prefix assignments are local to this command, not the following command.
        local_vars = dict(variables)
        for c in node.named_children:
            if c.type == "variable_assignment":
                n, v = c.child_by_field_name("name"), c.child_by_field_name("value")
                if n and v:
                    local_vars[_text(n)] = _shell_value(v, variables)
        words = [_shell_value(c, local_vars) for c in children]
        command = words[0].rsplit("/", 1)[-1]
        key, args = command, words[1:]
        if command in {"hdfs", "hadoop"} and args and args[0] in {"dfs", "fs"}:
            key = "hdfs dfs " + (args[1] if len(args) > 1 else "")
            args = args[2:]
        info = self.operations.get(key, {})
        uncertain = any(_dynamic(w) for w in words)
        certainty = "uncertain" if uncertain else "detected"
        paths = [w for w in args if not w.startswith("-")]
        sources, targets = [], []
        path_mode = info.get("paths")
        if path_mode:
            # Options with operands must not turn their operand into a fake path.
            operand_options = {"-t", "-q"} if key in {"hdfs dfs -put", "hdfs dfs -copyFromLocal"} else set()
            paths = []
            skip_next = False
            for word in args:
                if skip_next:
                    skip_next = False
                    continue
                if word in operand_options:
                    skip_next = True
                elif not word.startswith("-"):
                    paths.append(word)
            resource = lambda v: self.resource(v, "path", start, end, certainty)
            if path_mode == "transfer" and len(paths) >= 2:
                sources = [resource(v) for v in paths[:-1]]
                targets = [resource(paths[-1])]
            elif path_mode == "source":
                sources = [resource(v) for v in paths]
            elif path_mode == "target":
                targets = [resource(v) for v in paths]
            if path_mode == "transfer" and len(paths) < 2:
                sources = [resource(v) for v in paths]
                self.uncertain("tujuan transfer tidak tertulis atau argumen tidak lengkap; default command belum dianalisis.", start, end)
            if any(re.search(r"[*?\[]", p) for p in paths):
                self.uncertain("path memakai wildcard; file yang cocok bergantung pada filesystem.", start, end)
        item = self.add(key, start, end, _text(node), sources=sources, targets=targets, certainty=certainty,
                        context=context, parser="tree-sitter-bash")
        item["resolved_command"] = " ".join(words)
        if sources:
            item["description"] += ". Sumber: " + ", ".join(r["name"] for r in sources)
        if targets:
            item["description"] += ". Tujuan: " + ", ".join(r["name"] for r in targets)
        self.result["dependencies"].append({"name": command, "kind": "command", "lines": item["lines"], "certainty": "detected"})
        if uncertain:
            self.uncertain("command mengandung variabel atau substitusi yang belum terselesaikan.", start, end)
        if command in SQL_CLIENTS:
            for i, word in enumerate(words):
                if word.startswith(("--execute=", "--query=")):
                    self.sql(word.split("=", 1)[1], children[i].start_point.row + 1, context)
                    self.result["input_type"] = "Shell Script dengan embedded SQL"
                elif word.startswith("--file="):
                    self.dependency(word.split("=", 1)[1], start, end)
            for i, word in enumerate(words[:-1]):
                if word in {"-e", "--execute", "-q", "--query"}:
                    sqlnode = children[i + 1]
                    sql = words[i + 1]
                    self.sql(sql, sqlnode.start_point.row + 1, context)
                    self.result["input_type"] = "Shell Script dengan embedded SQL"
                elif word in {"-f", "--file"}:
                    self.dependency(words[i + 1], start, end)
            if node.parent and node.parent.type == "redirected_statement":
                for redirect in node.parent.named_children:
                    if redirect.type == "heredoc_redirect":
                        body = next((c for c in redirect.named_children if c.type == "heredoc_body"), None)
                        marker = next((c for c in redirect.named_children if c.type == "heredoc_start"), None)
                        if body:
                            sql = _text(body)
                            if marker and not any(q in _text(marker) for q in "'\"\\"):
                                sql = _resolve(sql, local_vars)
                            self.sql(sql, body.start_point.row + 1, context)
                            self.result["input_type"] = "Shell Script dengan embedded SQL"
        elif command in {"source", ".", "bash", "sh"} or command.endswith(".sh"):
            dep = next((x for x in args if not x.startswith("-")), words[0]) if not command.endswith(".sh") else words[0]
            self.dependency(dep, start, end)
            # source/eval may mutate variables in the current shell.
            if command in {"source", "."}:
                variables.clear()
        elif command == "spark-submit":
            apps = [v for v in args if re.search(r"\.(?:py|jar|R)$", v)]
            for app in apps:
                self.dependency(app, start, end)
            self.uncertain("source, target, dan efek Spark memerlukan isi aplikasi yang dipanggil.", start, end)
        elif not info:
            self.uncertain(f"efek command {command} belum didukung kamus operasi.", start, end)
            item["certainty"] = "uncertain"
        if command in {"eval", "read", "unset", "export", "declare"}:
            variables.clear()
        # Do not silently skip command substitutions or non-SQL heredocs.
        if any(c.type in {"command_substitution", "process_substitution"} for c in _walk(node)):
            self.uncertain("substitusi command dapat memiliki efek tambahan; tidak dijalankan atau dievaluasi.", start, end)
        if command not in SQL_CLIENTS and node.parent and node.parent.type == "redirected_statement":
            if any(c.type == "heredoc_redirect" for c in node.parent.named_children):
                self.uncertain("heredoc dikirim ke command selain klien SQL; isi tidak diasumsikan sebagai SQL.", start, node.parent.end_point.row + 1)

    def dependency(self, name, start, end):
        self.result["dependencies"].append({"name": name, "kind": "file", "certainty": "uncertain", "lines": {"start": start, "end": end}})
        self.uncertain(f"dependency {name} belum tersedia; isinya tidak dibaca atau dijalankan.", start, end)

    def finish(self):
        self.result["steps"].sort(key=lambda s: s["lines"]["start"])
        graph = self.result["graph"]
        resources = {}
        for step in self.result["steps"]:
            # IDs are opaque; labels never become executable DOT/HTML.
            if not step["sources"] and not step["targets"]:
                continue
            label = step["operation"]
            if step["transformations"]:
                label += "\n" + ", ".join(dict.fromkeys(t["operation"] for t in step["transformations"]))
            graph["nodes"].append({"id": step["id"], "label": label, "kind": "operation", "lines": step["lines"]})
            for field in ("sources", "targets"):
                for r in step[field]:
                    k = (r["kind"], r["name"])
                    if k not in resources:
                        resources[k] = f"resource-{len(resources) + 1}"
                        graph["nodes"].append({"id": resources[k], "label": r["name"], "kind": r["kind"], "lines": r["lines"]})
                    a, b = (resources[k], step["id"]) if field == "sources" else (step["id"], resources[k])
                    graph["edges"].append({"source": a, "target": b, "certainty": "uncertain" if step["context"] or step["certainty"] != "detected" else r["certainty"], "lines": step["lines"]})
        main_steps = [s for s in self.result["steps"] if s["effect"] not in {"parameter", "control", "delegate"}]
        self.result["summary"] = " ".join(s["description"] + "." for s in main_steps[:3]) if main_steps else f"Script memuat {len(self.result['steps'])} tahapan yang terdeteksi."
        if len(main_steps) > 3:
            self.result["summary"] += f" Ada {len(main_steps) - 3} proses lain; lihat tahapan proses."
        if self.result["uncertainties"]:
            self.result["summary"] += " Sebagian nilai, efek, atau jalur eksekusi tidak dapat dipastikan; lihat keterbatasan analisis."
        self.result["summary"] = "Analisis maksud kode (bukan bukti eksekusi): " + self.result["summary"]
        return self.result


def analyze_script(source: str, dialect: str = "hive", input_type: str = "auto", *, operations: dict | None = None) -> dict:
    if len(source) > MAX_INPUT:
        raise ValueError(f"Input maksimal {MAX_INPUT:,} karakter. Pisahkan script menjadi beberapa bagian.")
    if dialect not in {"hive", "impala", "spark", "ansi"}:
        raise ValueError("Dialek tidak didukung")
    if input_type not in {"auto", "sql", "shell"}:
        raise ValueError("Jenis input tidak didukung")
    analyzer = Analyzer(source, dialect, operations if operations is not None else load_operations())
    shell = input_type == "shell" or (input_type == "auto" and bool(re.search(
        r"(?m)^\s*(?:#!.*(?:bash|/sh)|(?:export\s+)?[A-Za-z_]\w*=|(?:hive|beeline|hdfs|hadoop|spark-submit|spark-sql|impala-shell|bash|sh|source|if|for|while|case|ssh|echo|cp|mv|rm|mkdir|cat)\b|\./\S+\.sh)", source)))
    if shell:
        analyzer.result["input_type"] = "Shell Script"
        analyzer.shell()
    else:
        analyzer.sql(source)
    return analyzer.finish()
