"""Test impact analysis: build a file-level import graph, then find tests that
(transitively) depend on the changed files. Selection is conservative: config or
fixture changes trigger the full suite."""
import ast, os, re
from collections import defaultdict, deque
from detect import walk, is_test, CODE_EXT, _read

JS_EXT = [".js", ".jsx", ".ts", ".tsx", ".mjs"]
FULL_RUN_FILES = {"package.json", "package-lock.json", "requirements.txt", "pyproject.toml", "setup.py",
                  "setup.cfg", "pytest.ini", "tox.ini", "conftest.py", "pom.xml", "build.gradle",
                  "build.gradle.kts", "jest.config.js", "vitest.config.js", "vite.config.js", "tsconfig.json"}
DOC_EXT = {".md", ".rst", ".txt", ".png", ".jpg", ".svg", ".gif"}


def _py_graph(root, src):
    names = defaultdict(set)  # dotted suffixes -> files
    for f in src:
        mod = f[:-3].split("/")
        if mod[-1] == "__init__":
            mod = mod[:-1]
        for i in range(len(mod)):
            names[".".join(mod[i:])].add(f)
    graph = {}
    for f in src:
        deps = set()
        try:
            tree = ast.parse(_read(root, f))
        except SyntaxError:
            graph[f] = deps
            continue
        pkg = f.split("/")[:-1]
        for n in ast.walk(tree):
            cands = []
            if isinstance(n, ast.Import):
                cands = [a.name for a in n.names]
            elif isinstance(n, ast.ImportFrom):
                base = n.module or ""
                if n.level:
                    up = pkg[:len(pkg) - (n.level - 1)] if n.level > 1 else pkg
                    base = ".".join([*up, *([base] if base else [])])
                cands = [base] + [f"{base}.{a.name}" if base else a.name for a in n.names]
            for c in cands:
                for hit in names.get(c, ()):
                    if hit != f:
                        deps.add(hit)
        graph[f] = deps
    return graph


def _resolve_js(srcset, frm, spec):
    base = os.path.normpath(os.path.join(os.path.dirname(frm), spec)).replace(os.sep, "/")
    for cand in [base, *[base + e for e in JS_EXT], *[f"{base}/index{e}" for e in JS_EXT]]:
        if cand in srcset:
            return cand
    return None


def _js_graph(root, src):
    srcset, graph = set(src), {}
    pat = re.compile(r"""(?:from\s+|import\s*\(\s*|require\s*\(\s*|import\s+)['"]([^'"]+)['"]""")
    for f in src:
        deps = set()
        for spec in pat.findall(_read(root, f)):
            if spec.startswith("."):
                t = _resolve_js(srcset, f, spec)
                if t and t != f:
                    deps.add(t)
        graph[f] = deps
    return graph


def _java_graph(root, src):
    cls = {os.path.splitext(os.path.basename(f))[0]: f for f in src}
    graph = {}
    for f in src:
        tokens = set(re.findall(r"\b[A-Z][A-Za-z0-9_]*\b", _read(root, f)))
        graph[f] = {cls[t] for t in tokens if t in cls and cls[t] != f}
    return graph


def count_tests(root, f):
    text = _read(root, f)
    if f.endswith(".py"):
        try:
            return max(1, sum(isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name.startswith("test")
                              for n in ast.walk(ast.parse(text))))
        except SyntaxError:
            return 1
    if f.endswith(".java"):
        return max(1, text.count("@Test"))
    return max(1, len(re.findall(r"\b(?:it|test)\s*(?:\.\w+)?\s*\(", text)))


def analyze(root, changed_paths, info):
    files = list(walk(root))
    src = [f for f in files if os.path.splitext(f)[1] in CODE_EXT]
    lang = info["language"]
    graph = (_py_graph if lang == "Python" else _java_graph if lang == "Java" else _js_graph)(
        root, [f for f in src if (f.endswith(".py") if lang == "Python" else f.endswith(".java")
                                  if lang == "Java" else not f.endswith((".py", ".java")))])
    rev = defaultdict(set)
    for a, bs in graph.items():
        for b in bs:
            rev[b].add(a)

    tests = sorted(f for f in graph if is_test(f))
    changed = sorted(set(changed_paths))
    full_reason = None
    for c in changed:
        base = os.path.basename(c)
        ext = os.path.splitext(c)[1]
        if base in FULL_RUN_FILES:
            full_reason = f"{c} is a build/test configuration file"
        elif is_test_dir(c) and ext not in CODE_EXT and ext not in DOC_EXT:
            full_reason = f"{c} is a test fixture/data file"
        if full_reason:
            break

    origin, dq = {}, deque()
    for c in changed:
        if c in graph:
            origin[c] = c
            dq.append(c)
    while dq:
        cur = dq.popleft()
        for dep in rev.get(cur, ()):
            if dep not in origin:
                origin[dep] = origin[cur]
                dq.append(dep)

    impacted = [t for t in tests if t in origin]
    selected = tests if full_reason else impacted
    per_test = {t: count_tests(root, t) for t in tests}
    return {
        "total_test_files": len(tests), "total_tests": sum(per_test.values()),
        "selected_test_files": selected, "selected_tests": sum(per_test[t] for t in selected),
        "skipped_test_files": [t for t in tests if t not in selected],
        "full_run_required": bool(full_reason), "full_run_reason": full_reason,
        "impacted": [{"test": t, "caused_by": origin[t], "tests": per_test[t]} for t in impacted],
        "graph_edges": sum(len(v) for v in graph.values()), "source_files": len(graph),
    }


def is_test_dir(path):
    return any(p in ("tests", "test", "__tests__", "fixtures") for p in path.split("/")[:-1])
