"""Real project detection: walks the checkout and inspects build/test files."""
import json, os, re, sys
from collections import Counter

SKIP_DIRS = {".git", "node_modules", "venv", ".venv", "__pycache__", "dist", "build", "target",
             ".idea", ".next", ".tox", ".pytest_cache", "coverage", ".gradle"}
CODE_EXT = {".py", ".js", ".jsx", ".ts", ".tsx", ".mjs", ".java"}


def walk(root):
    """Yield POSIX-style relative file paths, skipping vendored/build dirs."""
    for d, dirs, files in os.walk(root):
        dirs[:] = [x for x in dirs if x not in SKIP_DIRS]
        for f in files:
            yield os.path.relpath(os.path.join(d, f), root).replace(os.sep, "/")


def is_test(path):
    base = os.path.basename(path)
    parts = path.split("/")
    ext = os.path.splitext(base)[1]
    if ext == ".py":
        return base.startswith("test_") or base.endswith("_test.py") or "tests" in parts[:-1] or "test" in parts[:-1]
    if ext in {".js", ".jsx", ".ts", ".tsx", ".mjs"}:
        return bool(re.search(r"\.(test|spec)\.", base)) or "__tests__" in parts
    if ext == ".java":
        return "src/test" in path or base.endswith("Test.java") or base.endswith("Tests.java")
    return False


def _read(root, rel):
    try:
        with open(os.path.join(root, rel), encoding="utf-8", errors="ignore") as f:
            return f.read()
    except OSError:
        return ""


def detect(root):
    files = list(walk(root))
    top = {f for f in files if "/" not in f}
    exts = Counter(os.path.splitext(f)[1] for f in files if os.path.splitext(f)[1] in CODE_EXT)
    info = {"language": "Unknown", "build_tool": None, "framework": None, "setup_cmd": None,
            "file_count": len(files), "source_files": sum(exts.values()),
            "test_files": sum(1 for f in files if os.path.splitext(f)[1] in CODE_EXT and is_test(f))}

    if "pom.xml" in top:
        info.update(language="Java", build_tool="Maven", framework="JUnit")
    elif top & {"build.gradle", "build.gradle.kts"}:
        info.update(language="Java", build_tool="Gradle", framework="JUnit")
    elif "package.json" in top:
        try:
            pkg = json.loads(_read(root, "package.json"))
        except ValueError:
            pkg = {}
        deps = {**pkg.get("dependencies", {}), **pkg.get("devDependencies", {})}
        fw = next((n for n in ("vitest", "jest", "mocha") if n in deps), "npm")
        lang = "TypeScript" if "typescript" in deps or exts.get(".ts") or exts.get(".tsx") else "JavaScript"
        info.update(language=lang, build_tool="npm", framework=fw,
                    setup_cmd=["npm", "ci"] if "package-lock.json" in top else ["npm", "install"])
    elif top & {"pyproject.toml", "requirements.txt", "setup.py", "setup.cfg", "pytest.ini", "tox.ini"} or exts.get(".py"):
        blob = " ".join(_read(root, f) for f in top
                        if f.startswith("requirements") or f in {"pyproject.toml", "setup.cfg", "tox.ini", "pytest.ini"})
        uses_pytest = ("pytest" in blob or "conftest.py" in files or "pytest.ini" in top or
                       any("import pytest" in _read(root, f) for f in files if is_test(f) and f.endswith(".py")))
        build = ("pip (pyproject)" if "pyproject.toml" in top else "pip" if any(f.startswith("requirements") for f in top)
                 else "setuptools" if "setup.py" in top else "python")
        req = next((f for f in sorted(top) if f.startswith("requirements") and f.endswith(".txt")), None)
        info.update(language="Python", build_tool=build, framework="pytest" if uses_pytest else "unittest",
                    setup_cmd=[sys.executable, "-m", "pip", "install", "-r", req] if req else None)
    return info


def _java_classes(files):
    return [os.path.splitext(os.path.basename(f))[0] for f in files]


def build_cmd(info, test_files=None):
    """argv for the test command. test_files=None means the full suite.
    Returns (argv, selective) where selective=False means the framework can't filter."""
    fw, tool, py = info["framework"], info["build_tool"], os.environ.get("GREENCI_PYTHON", sys.executable)
    sel = test_files is not None
    if info["language"] == "Python":
        if fw == "pytest":
            return [py, "-m", "pytest", "-q", *(test_files or [])], True
        mods = [os.path.splitext(f)[0].replace("/", ".") for f in (test_files or [])]
        return ([py, "-m", "unittest", *mods] if sel else [py, "-m", "unittest", "discover"]), True
    if tool == "npm":
        if fw == "jest":
            return ["npx", "--no-install", "jest", *(test_files or [])], True
        if fw == "vitest":
            return ["npx", "--no-install", "vitest", "run", *(test_files or [])], True
        if fw == "mocha":
            return ["npx", "--no-install", "mocha", *(test_files or [])], True
        return ["npm", "test", "--silent"], False
    if tool == "Maven":
        cmd = ["mvn", "-q", "-B", "test"]
        if sel:
            cmd += ["-Dtest=" + ",".join(_java_classes(test_files)), "-DfailIfNoTests=false"]
        return cmd, True
    if tool == "Gradle":
        cmd = ["gradle", "test", "--no-daemon"]
        for c in _java_classes(test_files or []):
            cmd += ["--tests", c]
        return cmd, True
    return None, False
