p = "runner.py"
s = open(p, encoding="utf-8").read()

def rep(old, new):
    global s
    assert old in s, "pattern not found: " + old[:50]
    s = s.replace(old, new)

rep("import os, subprocess, threading, time", "import os, shutil, subprocess, threading, time")
rep("def measure(argv, cwd, timeout=1800, env=None):\n    out = []", '''def _kill_tree(p):
    try:
        victims = psutil.Process(p.pid).children(recursive=True)
    except psutil.Error:
        victims = []
    for v in victims:
        try:
            v.kill()
        except psutil.Error:
            pass
    p.kill()


def measure(argv, cwd, timeout=1800, env=None):
    argv = [shutil.which(argv[0]) or argv[0], *argv[1:]]  # Windows: resolves mvn.cmd, npm.cmd
    out = []''')
rep("            try:\n                os.killpg(p.pid, 9)\n            except OSError:\n                p.kill()", "            _kill_tree(p)")
rep("env={**os.environ, **(env or {})}, start_new_session=True)", "env={**os.environ, **(env or {})})")
open(p, "w", encoding="utf-8").write(s)
print("runner.py patched")
